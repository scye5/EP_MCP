"""Direct TLS only. Each personal MCP key owns one short-lived TDIC binding."""

import hashlib
import re
import secrets
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address, ip_network
from pathlib import Path
from time import monotonic

import anyio
from anyio.abc import TaskGroup, TaskStatus
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import Message, Receive, Scope, Send

from ep_mcp.access_audit import AccessAudit, AuditSession
from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AuthenticatedTDIC, LiveEPError
from ep_mcp.config import ConfigurationError, ServerConfig
from ep_mcp.cloud_portal import portal

TTL = 3600
Factory = Callable[[EPCredential, AuditSession], StreamableHTTPSessionManager]
NO_STORE = {"Cache-Control": "no-store"}


def read_keys(path: Path) -> set[str]:
    """Provision one digest per user. Never load raw bearer keys."""
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeError):
        raise ConfigurationError("Cannot read personal MCP key digests.") from None
    if (
        not 1 <= len(lines) <= 128
        or len(set(lines)) != len(lines)
        or not all(re.fullmatch("[0-9a-f]{64}", line) for line in lines)
    ):
        raise ConfigurationError("Expected 1–128 unique lowercase SHA-256 digests.")
    return set(lines)


def principal(headers: Headers) -> str | None:
    values = headers.getlist("x-ep-mcp-access-token")
    for value in headers.getlist("authorization"):
        if not value.lower().startswith("bearer "):
            return None
        values.append(value[7:])
    if len(values) != 1 or not re.fullmatch("[A-Za-z0-9_-]{32,256}", values[0]):
        return None
    return hashlib.sha256(values[0].encode("ascii")).hexdigest()


@dataclass(frozen=True)
class VerifiedTDIC:
    account_id: int
    permissions: tuple[str, ...]


async def verify(credential: EPCredential) -> VerifiedTDIC:
    """Validate eligibility against TDIC without requesting candidate records."""
    async with AuthenticatedTDIC(
        credential.token,
        permissions=("WXT_ACCESS", "TA_TOOLS", "FXT_ACCESS", "FXT_VIEW"),
        denial_message="TDIC access denied",
        expires_at=credential.expires_at,
        policy=HttpPolicy(total_seconds=10, max_bytes=65536, retries=0),
    ) as client:
        await client.revalidate()
        return VerifiedTDIC(client.verified_identity, tuple(sorted(client.granted)))


@dataclass
class Lease:
    manager: StreamableHTTPSessionManager
    deadline: float
    stop: anyio.Event
    audit: AuditSession
    identity: VerifiedTDIC
    expires_at: datetime
    credential: EPCredential
    bearer: SecretStr | None = None
    bearer_digest: str | None = None
    access_deadline: float | None = None


class PrivateEndpoint:
    def __init__(
        self, config: ServerConfig, factory: Factory, public: StreamableHTTPSessionManager | None
    ):
        self.keys = read_keys(config.http_user_keys) if config.http_user_keys else None
        self.attempts: deque[tuple[float, str]] = deque()
        self.origins = set(config.http_trusted_proxy_origins)
        self.hosts = {origin.removeprefix("https://") for origin in self.origins}
        self.hosts.update(host + ":443" for host in list(self.hosts) if ":" not in host)
        self.networks = [ip_network(value) for value in config.http_allowed_network]
        self.factory = factory
        self.oauth = config.http_oauth
        self.public = public
        self.active: dict[str, Lease] = {}
        self.account_keys: dict[int, str] = {}
        self.audit = AccessAudit(config.http_audit_dir)
        self.pending: set[str] = set()
        self.tasks: TaskGroup

    @asynccontextmanager
    async def lifespan(self, app: Starlette) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            stack.callback(self.audit.close)
            if self.public is not None:
                await stack.enter_async_context(self.public.run())
            tasks = await stack.enter_async_context(anyio.create_task_group())
            self.tasks = tasks
            try:
                yield
            finally:
                tasks.cancel_scope.cancel()

    async def maintain(
        self, key: str, lease: Lease, previous_key: str | None, *, task_status: TaskStatus[None]
    ) -> None:
        # Tear down the SDK manager and every owned session before releasing the account reservation.
        outcome = "shutdown"
        try:
            async with lease.manager.run():
                self.active[key] = lease
                if previous_key is not None:
                    previous = self.active.pop(previous_key, None)
                    if previous is not None:
                        previous.stop.set()
                        self.audit.record("tdic_binding_replaced", session=previous.audit)
                self.audit.record("tdic_binding_started", session=lease.audit)
                task_status.started()
                try:
                    with anyio.move_on_after(max(0, lease.deadline - monotonic())):
                        await lease.stop.wait()
                    outcome = "revoked" if lease.stop.is_set() else "expired"
                finally:
                    if self.active.get(key) is lease:
                        del self.active[key]
        finally:
            if self.account_keys.get(lease.identity.account_id) == key:
                if previous_key is not None and previous_key in self.active:
                    self.account_keys[lease.identity.account_id] = previous_key
                else:
                    del self.account_keys[lease.identity.account_id]
            self.audit.record("tdic_binding_ended", session=lease.audit, outcome=outcome)

    async def bind(
        self, key: str, request: Request, *, replace_existing: bool = False,
        bearer: str | None = None,
    ) -> int:
        if key in self.pending or key in self.active:
            return 409
        if len(self.pending) >= 16 or (
            not replace_existing and len(self.pending) + len(self.active) >= 16
        ):
            return 429
        if request.headers.getlist("content-type") != ["application/octet-stream"]:
            return 415
        self.pending.add(key)
        reservation: int | None = None
        previous_key: str | None = None
        try:
            data = bytearray()
            try:
                with anyio.fail_after(10):
                    async for chunk in request.stream():
                        if len(data) + len(chunk) > 8192:
                            return 413
                        data.extend(chunk)
                if not re.fullmatch(rb"[!-~]+", data):
                    return 400
                expires_at = datetime.now(UTC) + timedelta(seconds=TTL)
                deadline = monotonic() + TTL
                credential = EPCredential(SecretStr(data.decode("ascii")), expires_at)
            finally:
                data.clear()
            identity = await verify(credential)
            audit = self.audit.session(identity.account_id)
            previous_key = self.account_keys.get(identity.account_id)
            if previous_key is not None and (not replace_existing or previous_key not in self.active):
                self.audit.record("tdic_account_busy", session=audit, outcome="active_binding")
                return 409
            if previous_key is None and len(self.account_keys) >= 16:
                return 429
            # Reserve synchronously between identity verification and starting the manager.
            self.account_keys[identity.account_id] = key
            reservation = identity.account_id
            credential = replace(
                credential, account_id=identity.account_id,
                binding_permissions=frozenset(identity.permissions),
            )
            lease = Lease(
                self.factory(credential, audit), deadline, anyio.Event(), audit, identity, expires_at,
                credential, SecretStr(bearer) if bearer is not None else None, key,
            )
            await self.tasks.start(self.maintain, key, lease, previous_key)
            reservation = None
            return 204
        except LiveEPError as exc:
            self.audit.record("tdic_verification_failed", outcome=exc.kind)
            return (
                403
                if exc.kind in ("authentication", "forbidden", "revoked", "expired")
                else 503
            )
        except TimeoutError:
            return 408
        finally:
            if reservation is not None and self.account_keys.get(reservation) == key and key not in self.active:
                if previous_key is not None and previous_key in self.active:
                    self.account_keys[reservation] = previous_key
                else:
                    del self.account_keys[reservation]
            self.pending.discard(key)

    async def issue(self, peer: str, request: Request) -> Response:
        """Throttle before contacting TDIC. Only the new MCP secret leaves this endpoint."""
        now = monotonic()
        while self.attempts and self.attempts[0][0] <= now - 60:
            self.attempts.popleft()
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if len(self.attempts) >= 60 or sum(p == peer for _, p in self.attempts) >= 10:
            self.audit.record("tdic_bind_throttled", http_status=429)
            return Response(status_code=429, headers=headers)
        self.attempts.append((now, peer))
        secret = secrets.token_urlsafe(32)
        digest = hashlib.sha256(secret.encode("ascii")).hexdigest()
        replace_header = request.headers.getlist("x-ep-replace-binding")
        if replace_header not in ([], ["true"]):
            return Response(status_code=400, headers=headers)
        status = await self.bind(digest, request, replace_existing=bool(replace_header), bearer=secret)
        if status != 204:
            self.audit.record("tdic_binding_rejected", http_status=status)
            return Response(status_code=status, headers=headers)
        return Response(secret, media_type="text/plain", headers=headers)

    def binding_key(self, bearer_digest: str | None) -> str | None:
        if bearer_digest is None:
            return None
        if self.keys is not None:
            return bearer_digest if bearer_digest in self.keys else None
        now = monotonic()
        return next((
            key for key, lease in self.active.items()
            if lease.bearer_digest == bearer_digest and now < lease.deadline
            and (lease.access_deadline is None or now < lease.access_deadline)
        ), None)

    def oauth_challenge(self, path: str) -> str:
        origin = next(iter(self.origins))
        metadata = origin + "/.well-known/oauth-protected-resource" + path
        return f'Bearer resource_metadata="{metadata}", scope="tdic"'

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = Headers(scope=scope)
        client = scope.get("client")
        try:
            peer = ip_address(client[0]) if client else None
        except ValueError:
            peer = None
        hosts = headers.getlist("host")
        origins = headers.getlist("origin")
        key = self.binding_key(principal(headers))
        if (
            scope["scheme"] != "https"
            or not peer
            or (self.networks and not any(peer in net for net in self.networks))
            or len(hosts) != 1
            or hosts[0] not in self.hosts
            or (origins and (len(origins) != 1 or origins[0] not in self.origins))
            or scope["query_string"]
            or "tdic-token" in headers
            or "x-ep-tdic-token" in headers
        ):
            status = 403
        elif self.keys is None and scope["path"] == "/authorize":
            if scope["method"] in ("GET", "HEAD"):
                await portal(connect=self.oauth)(scope, receive, send)
                return
            if (
                origins == ["https://" + hosts[0].removesuffix(":443")]
                and "authorization" not in headers
                and "x-ep-mcp-access-token" not in headers
            ):
                result = await self.issue(str(peer), Request(scope, receive))
                await result(scope, receive, send)
                return
            status = 403
        elif (
            self.public is not None
            and scope["path"] == "/mcp"
            and "authorization" not in headers
            and "x-ep-mcp-access-token" not in headers
        ):
            await self.public.asgi_app(scope, receive, send)
            return
        elif key is None:
            status = 401
            self.audit.record(
                "tdic_access_denied",
                operation="session_management" if scope["path"] == "/tdic-session" else "mcp",
                http_status=status,
            )
        elif scope["path"] == "/tdic-session":
            if scope["method"] == "POST":
                status = await self.bind(key, Request(scope, receive))
                if status != 204:
                    self.audit.record("tdic_binding_rejected", http_status=status)
            elif scope["method"] in ("GET", "HEAD"):
                lease = self.active.get(key)
                if lease is None or monotonic() >= lease.deadline:
                    status = 403
                else:
                    self.audit.record("tdic_binding_status_read", session=lease.audit)
                    await JSONResponse(
                        {
                            "status": "bound",
                            "expires_at": (
                                lease.expires_at if lease.access_deadline is None else
                                datetime.now(UTC) + timedelta(seconds=max(0, lease.access_deadline - monotonic()))
                            ).isoformat(),
                            "permissions_at_binding": lease.identity.permissions,
                        },
                        headers=NO_STORE,
                    )(scope, receive, send)
                    return
            elif key in self.pending:
                status = 409
            else:
                old = self.active.pop(key, None)
                if old:
                    self.audit.record("tdic_revoke_requested", session=old.audit)
                    old.stop.set()
                status = 204
        else:
            lease = self.active.get(key)
            if lease is None or monotonic() >= lease.deadline:
                status = 403
                self.audit.record("tdic_access_denied", operation="mcp", http_status=status)
            else:
                # The transport authenticates the bearer. The SDK sees only this binding's namespace.
                clean = [
                    (k, v)
                    for k, v in scope["headers"]
                    if k.lower() not in (b"authorization", b"x-ep-mcp-access-token", b"cookie")
                ]

                async def private_response(message: Message) -> None:
                    if message["type"] == "http.response.start":
                        response_headers = [
                            (k, v) for k, v in message.get("headers", [])
                            if k.lower() != b"cache-control"
                        ]
                        message = {**message, "headers": [*response_headers, (b"cache-control", b"no-store")]}
                        status_code = message["status"]
                        if status_code >= 400 or scope["method"] == "DELETE":
                            self.audit.record(
                                "tdic_mcp_transport", session=lease.audit,
                                operation=scope["method"], http_status=status_code,
                            )
                    await send(message)

                await lease.manager.asgi_app({**scope, "headers": clean}, receive, private_response)
                return
        challenge = "Bearer"
        if self.oauth and scope["path"] in ("/mcp", "/mcp/tdic") and len(hosts) == 1:
            challenge = self.oauth_challenge(scope["path"])
        response_headers = {**NO_STORE, "WWW-Authenticate": challenge} if status == 401 else NO_STORE
        await Response(status_code=status, headers=response_headers)(scope, receive, send)


def private_app(
    config: ServerConfig, factory: Factory, *, public: StreamableHTTPSessionManager | None = None
) -> Starlette:
    endpoint = PrivateEndpoint(config, factory, public)
    routes = [
            *(
                [Route("/authorize", endpoint, methods=["GET", "POST"])]
                if config.http_self_service
                else []
            ),
            Route(
                "/tdic-session",
                endpoint,
                methods=["GET", "DELETE"] if config.http_self_service else ["GET", "POST", "DELETE"],
            ),
            Route("/mcp", endpoint, methods=["POST", "GET", "DELETE"]),
        ]
    # Build and exercise this separately before enabling OAuth in production.
    if config.http_self_service and config.http_oauth:
        from ep_mcp.shared_oauth import oauth_routes

        routes += oauth_routes(endpoint)
        routes.append(Route("/mcp/tdic", endpoint, methods=["POST", "GET", "DELETE"]))
    return Starlette(routes=routes, lifespan=endpoint.lifespan)
