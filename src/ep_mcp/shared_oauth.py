"""OAuth transport for a single shared short-lived bearer per TDIC binding."""

from __future__ import annotations

import hashlib
import re
from collections import deque
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from secrets import token_urlsafe
from time import monotonic, time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import anyio
from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError,
    RefreshToken, RegistrationError, TokenError,
)
from mcp.server.auth.routes import build_metadata, create_auth_routes, create_protected_resource_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyHttpUrl, SecretStr
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import Receive, Scope, Send

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.live_ep import LiveEPError
from ep_mcp.cloud_portal import portal
from ep_mcp.private_http import NO_STORE, TTL, Lease, PrivateEndpoint, verify

SCOPE = "tdic"
ACCESS_SECONDS = 300
TICKET_SECONDS = 300
UNCONFIRMED_CLIENT_SECONDS = 600


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def loopback(uri: str) -> bool:
    parsed = urlsplit(uri)
    return (
        parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "::1", "localhost")
        and parsed.port is not None and not parsed.username and not parsed.password
        and not parsed.query and not parsed.fragment and parsed.path.startswith("/")
    )


@dataclass(frozen=True)
class Pending:
    client: OAuthClientInformationFull
    params: AuthorizationParams
    until: float


class SharedOAuth:
    def __init__(self, endpoint: PrivateEndpoint, origin: str):
        self.endpoint = endpoint
        self.origin = origin
        self.resources = (origin + "/mcp/tdic", origin + "/mcp")
        self.clients: dict[str, tuple[OAuthClientInformationFull, float]] = {}
        self.pending: dict[str, Pending] = {}
        self.codes: dict[str, AuthorizationCode] = {}
        self.refresh: dict[str, RefreshToken] = {}

    def prune(self) -> None:
        now = time()
        self.clients = {k: v for k, v in self.clients.items() if v[1] > now}
        self.pending = {k: v for k, v in self.pending.items() if v.until > now}
        self.codes = {k: v for k, v in self.codes.items() if v.expires_at > now}
        self.refresh = {
            k: v for k, v in self.refresh.items()
            if (v.expires_at or 0) > now and v.subject in self.endpoint.active
        }

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        entry = self.clients.get(client_id)
        return entry[0] if entry is not None and entry[1] > time() else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        self.prune()
        if (client_info.token_endpoint_auth_method != "none" or not client_info.redirect_uris
                or not all(loopback(str(uri)) for uri in client_info.redirect_uris)):
            raise RegistrationError("invalid_redirect_uri", "Use a public client with HTTP loopback redirects.")
        if not client_info.client_id or len(self.clients) >= 256:
            raise RegistrationError("invalid_client_metadata", "Client registration capacity reached.")
        self.clients[client_info.client_id] = (client_info, time() + UNCONFIRMED_CLIENT_SECONDS)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        self.prune()
        if (params.resource not in (None, *self.resources)
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", params.code_challenge)
                or not loopback(str(params.redirect_uri))):
            raise AuthorizeError("invalid_request", "Use PKCE S256 and the EP MCP TDIC resource.")
        if len(self.pending) >= 128:
            raise AuthorizeError("temporarily_unavailable", "Too many pending authorizations.")
        ticket = token_urlsafe(32)
        self.pending[digest(ticket)] = Pending(client, params, time() + TICKET_SECONDS)
        return f"{self.origin}/oauth/consent/{ticket}"

    async def consent(self, request: Request) -> Response:
        ticket = digest(request.path_params["ticket"])
        pending = self.pending.get(ticket)
        if pending is None or pending.until <= time():
            return Response(status_code=404, headers=NO_STORE)
        if request.method in ("GET", "HEAD"):
            return portal(oauth=True)
        if (request.headers.getlist("origin") != [self.origin]
                or request.headers.getlist("content-type") != ["application/octet-stream"]):
            return Response(status_code=403, headers=NO_STORE)
        self.pending.pop(ticket, None)
        peer = request.client.host if request.client else ""
        now = monotonic()
        attempts = self.endpoint.attempts
        while attempts and attempts[0][0] <= now - 60:
            attempts.popleft()
        if len(attempts) >= 60 or sum(host == peer for _, host in attempts) >= 10:
            return Response(status_code=429, headers=NO_STORE)
        attempts.append((now, peer))
        data = bytearray()
        try:
            with anyio.fail_after(10):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > 8192:
                        return Response(status_code=413, headers=NO_STORE)
                    data.extend(chunk)
            if not re.fullmatch(rb"[!-~]+", data):
                return Response(status_code=400, headers=NO_STORE)
            secret = SecretStr(data.decode("ascii"))
        except TimeoutError:
            return Response(status_code=408, headers=NO_STORE)
        finally:
            data.clear()
        expires = datetime.now(UTC) + timedelta(seconds=TTL)
        try:
            credential = EPCredential(secret, expires)
            identity = await verify(credential)
            key = self.endpoint.account_keys.get(identity.account_id)
            if key is not None:
                lease = self.endpoint.active.get(key)
                if lease is None or monotonic() >= lease.deadline:
                    return Response(status_code=409, headers=NO_STORE)
            else:
                if len(self.endpoint.account_keys) >= 16:
                    return Response(status_code=429, headers=NO_STORE)
                key = digest(token_urlsafe(32))
                audit = self.endpoint.audit.session(identity.account_id)
                bound = replace(credential, account_id=identity.account_id,
                                binding_permissions=frozenset(identity.permissions))
                lease = Lease(self.endpoint.factory(bound, audit), monotonic() + TTL,
                              anyio.Event(), audit, identity, expires, bound)
                self.endpoint.account_keys[identity.account_id] = key
                try:
                    await self.endpoint.tasks.start(self.endpoint.maintain, key, lease, None)
                finally:
                    if key not in self.endpoint.active and self.endpoint.account_keys.get(identity.account_id) == key:
                        del self.endpoint.account_keys[identity.account_id]
        except LiveEPError:
            return Response(status_code=403, headers=NO_STORE)
        client_id = pending.client.client_id or ""
        self.clients[client_id] = (pending.client, time() + TTL + TICKET_SECONDS)
        self.prune()
        if len(self.codes) >= 256:
            return Response(status_code=429, headers=NO_STORE)
        params = pending.params
        code = token_urlsafe(32)
        self.codes[digest(code)] = AuthorizationCode(
            code=digest(code), scopes=[SCOPE], expires_at=time() + 60,
            client_id=pending.client.client_id or "", code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource, subject=key,
        )
        uri = urlsplit(str(params.redirect_uri))
        query = parse_qsl(uri.query) + [("code", code)]
        if params.state is not None:
            query.append(("state", params.state))
        return JSONResponse({"redirect_uri": urlunsplit(uri._replace(query=urlencode(query)))}, headers=NO_STORE)

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        return self.codes.get(digest(authorization_code))

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode):
        code = self.codes.pop(authorization_code.code, None)
        if code is None or code != authorization_code or code.client_id != client.client_id:
            raise TokenError("invalid_grant")
        return self.issue(client, code.subject, code.resource)

    def issue(self, client: OAuthClientInformationFull, subject: str | None, resource: str | None) -> OAuthToken:
        key = subject or ""
        lease = self.endpoint.active.get(key)
        now = monotonic()
        if lease is None or lease.deadline <= now + 1:
            raise TokenError("invalid_grant", "The TDIC binding has expired. Authorize again.")
        self.prune()
        if not client.client_id or len(self.refresh) >= 256:
            raise TokenError("invalid_grant", "Credential capacity reached.")
        if lease.bearer is None or (lease.access_deadline is not None and lease.access_deadline <= now):
            bearer = token_urlsafe(32)
            lease.bearer = SecretStr(bearer)
            lease.bearer_digest = digest(bearer)
            lease.access_deadline = min(now + ACCESS_SECONDS, lease.deadline)
            self.endpoint.audit.record("tdic_oauth_access_issued", session=lease.audit)
        raw_refresh = token_urlsafe(32)
        refresh_digest = digest(raw_refresh)
        self.refresh[refresh_digest] = RefreshToken(
            token=refresh_digest, client_id=client.client_id, scopes=[SCOPE],
            expires_at=int(time() + lease.deadline - now), resource=resource, subject=key,
        )
        return OAuthToken(
            access_token=lease.bearer.get_secret_value(),
            refresh_token=raw_refresh,
            expires_in=max(1, int((lease.access_deadline or lease.deadline) - now)),
            scope=SCOPE,
        )

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str):
        return self.refresh.get(digest(refresh_token))

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]):
        lease = self.endpoint.active.get(refresh_token.subject or "")
        if lease is None or refresh_token.client_id != client.client_id:
            raise TokenError("invalid_grant")
        try:
            identity = await verify(lease.credential)
        except LiveEPError as exc:
            raise TokenError("invalid_grant", "TDIC authorization must be verified again.") from exc
        if identity != lease.identity:
            raise TokenError("invalid_grant", "TDIC identity or permissions changed.")
        if self.refresh.pop(refresh_token.token, None) != refresh_token:
            raise TokenError("invalid_grant")
        self.endpoint.audit.record("tdic_oauth_refresh", session=lease.audit)
        return self.issue(client, refresh_token.subject, refresh_token.resource)

    async def load_access_token(self, token: str):
        return None

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        # Whole-account revocation stays at DELETE /tdic-session; MCP DELETE closes one session.
        if isinstance(token, RefreshToken):
            self.refresh.pop(token.token, None)


def oauth_routes(endpoint: PrivateEndpoint) -> list[Route | Mount]:
    if len(endpoint.origins) != 1:
        raise ValueError("Shared OAuth requires a single configured HTTPS origin.")
    origin = next(iter(endpoint.origins))
    provider = SharedOAuth(endpoint, origin)
    issuer = AnyHttpUrl(origin + "/oauth")
    registration = ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE])
    revocation = RevocationOptions(enabled=False)
    metadata = build_metadata(issuer, None, registration, revocation)
    metadata.token_endpoint_auth_methods_supported = ["none"]
    sdk_routes = create_auth_routes(provider, issuer, client_registration_options=registration)
    sdk_routes = [route for route in sdk_routes if not route.path.startswith("/.well-known/")]
    sdk_routes.append(Route("/consent/{ticket}", provider.consent, methods=["GET", "POST"]))
    protected = [
        route for url in provider.resources
        for route in create_protected_resource_routes(AnyHttpUrl(url), [issuer], [SCOPE])
    ]
    inner = Starlette(routes=[*protected, Mount("/oauth", routes=sdk_routes)])

    async def metadata_response(_: Request) -> Response:
        return JSONResponse(metadata.model_dump(mode="json", exclude_none=True), headers=NO_STORE)

    inner.router.routes.append(Route("/.well-known/oauth-authorization-server/oauth", metadata_response))

    registration_attempts: deque[tuple[float, str]] = deque()

    class Guard:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            headers = Headers(scope=scope)
            client = scope.get("client")
            try:
                peer = ip_address(client[0]) if client else None
            except ValueError:
                peer = None
            if (scope["scheme"] != "https" or headers.getlist("host") != [urlsplit(origin).netloc]
                    or peer is None or (endpoint.networks and not any(peer in net for net in endpoint.networks))):
                await Response(status_code=403, headers=NO_STORE)(scope, receive, send)
                return
            if scope["path"] == "/oauth/register" and scope["method"] == "POST":
                now = monotonic()
                while registration_attempts and registration_attempts[0][0] <= now - 60:
                    registration_attempts.popleft()
                peer_key = str(peer)
                if len(registration_attempts) >= 60 or sum(
                    host == peer_key for _, host in registration_attempts
                ) >= 10:
                    await JSONResponse(
                        {"error": "temporarily_unavailable"},
                        status_code=429,
                        headers={**NO_STORE, "Retry-After": "60"},
                    )(scope, receive, send)
                    return
                registration_attempts.append((now, peer_key))
            await inner(scope, receive, send)

    guarded = Guard()
    return [
        Route("/.well-known/oauth-authorization-server/oauth", guarded, methods=["GET", "OPTIONS"]),
        Route("/.well-known/oauth-protected-resource/mcp/tdic", guarded, methods=["GET", "OPTIONS"]),
        Route("/.well-known/oauth-protected-resource/mcp", guarded, methods=["GET", "OPTIONS"]),
        Route("/oauth/{path:path}", guarded, methods=["GET", "POST", "OPTIONS"]),
    ]
