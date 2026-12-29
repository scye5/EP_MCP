"""Session-isolated Streamable HTTP for offline EP and public archives."""

import hmac
import os
import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

import uvicorn
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from mcp import types
from mcp.server import Server
from mcp.server.models import InitializationOptions
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.message import SessionMessage
from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from ep_mcp.access_audit import AuditSession
from ep_mcp.config import ConfigurationError, ServerConfig
from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.server import open_server
from ep_mcp.services.investigation import Investigation
from ep_mcp.private_http import private_app


class SessionServer(Server[object, types.ClientRequest]):
    """Create an independent EP service for each SDK-managed session."""

    def __init__(
        self, config: ServerConfig, credential: EPCredential | None = None,
        *, audit: AuditSession | None = None, oauth_origin: str | None = None,
    ) -> None:
        super().__init__("ep-mcp")
        self.config = config
        self.credential = credential
        self.audit = audit
        self.oauth_origin = oauth_origin
        self.shared_public_archives: Investigation | None = None

    async def run(
        self,
        read_stream: MemoryObjectReceiveStream[SessionMessage | Exception],
        write_stream: MemoryObjectSendStream[SessionMessage],
        initialization_options: InitializationOptions,
        raise_exceptions: bool = False,
        stateless: bool = False,
    ) -> None:
        # The manager owns transport sessions; EP owns each session's providers,
        # result store and tool registration. Use the actual service capabilities.
        async with open_server(
            self.config, credential=self.credential, shared_public_archives=self.shared_public_archives,
            audit=self.audit, oauth_origin=self.oauth_origin,
        ) as server:
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
                raise_exceptions=raise_exceptions,
                stateless=stateless,
            )


class PublicTestGuard:
    """Constrain the temporary plaintext listener to approved direct peers."""

    def __init__(self, app: ASGIApp, networks: tuple[str, ...]) -> None:
        self.app = app
        self.networks = tuple(ip_network(net) for net in networks)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            client = scope.get("client")
            try:
                peer = ip_address(client[0]) if client else None
            except ValueError:
                peer = None
            blocked = {b"authorization", b"x-ep-mcp-access-token", b"tdic-token", b"cookie"}
            if (peer is None or not any(peer in net for net in self.networks)
                    or scope["query_string"] or any(k.lower() in blocked for k, _ in scope["headers"])):
                await PlainTextResponse("Forbidden", status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class AccessTokenMiddleware:
    """Authorize every HTTP request before allocating or accessing an MCP session."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token.encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            values = [value for name, value in scope["headers"] if name == b"x-ep-mcp-access-token"]
            bearer = [value[7:] for name, value in scope["headers"]
                      if name == b"authorization" and value[:7].lower() == b"bearer "]
            supplied = values + bearer
            if len(supplied) != 1 or not hmac.compare_digest(supplied[0], self.token):
                await PlainTextResponse("Unauthorized", status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_http_app(config: ServerConfig, *, access_token: str | None = None,
                    credential: EPCredential | None = None) -> Starlette:
    """Expose the test service on /mcp using bounded stateful sessions."""
    config = ServerConfig.model_validate({**config.model_dump(), "transport": "streamable-http"})
    if config.http_public_test and (access_token is not None or credential is not None):
        raise ConfigurationError("Plain HTTP testing forbids credentials.")
    if config.personal_http:
        if access_token is not None or credential is not None:
            raise ConfigurationError("Personal HTTP sessions cannot use shared credentials.")
        origins = list(config.http_trusted_proxy_origins)
        oauth_origin = origins[0] if config.http_self_service and config.http_oauth and origins else None
        hosts = [urlsplit(origin).netloc for origin in origins]
        hosts += [host + ":443" for host in hosts if ":" not in host]

        def manager_for(
            server: SessionServer, *, max_sessions: int
        ) -> StreamableHTTPSessionManager:
            return StreamableHTTPSessionManager(
                app=server,
                security_settings=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins),
                json_response=True, max_sessions=max_sessions, session_idle_timeout=300,
                max_request_body_size=1024 * 1024,
            )

        def factory(bound: EPCredential, audit: AuditSession) -> StreamableHTTPSessionManager:
            return manager_for(
                SessionServer(authorized, bound, audit=audit, oauth_origin=oauth_origin),
                max_sessions=4,
            )

        authorized = config
        public = None
        public_server = None
        if config.http_self_service:
            authorized = ServerConfig.model_validate({
                **config.model_dump(),
                "ep_mode": "live",
                "ep_candidate_discovery_live": True,
            })
            profile = ServerConfig.model_validate({
                **config.model_dump(),
                "http_self_service": False,
                "http_allow_live_ep": False,
                "http_public_archives": True,
                "http_allowed_network": (),  # Enforced at the shared HTTPS ingress.
                "ep_mode": "offline",
                "ep_query": None,
                "ep_candidate_discovery_live": False,
                "ep_observation_mode": config.observation_mode,
            })
            public_server = SessionServer(profile, oauth_origin=oauth_origin)
            public = manager_for(public_server, max_sessions=16)
        app = private_app(config, factory, public=public)
        if public_server is not None and public_server.config.archive_mode == "live":
            original_lifespan = app.router.lifespan_context

            @asynccontextmanager
            async def public_archive_lifespan(app: Starlette) -> AsyncIterator[None]:
                assert public_server is not None
                async with AsyncExitStack() as stack:
                    public_server.shared_public_archives = await open_archives(public_server.config, stack)
                    try:
                        async with original_lifespan(app):
                            yield
                    finally:
                        public_server.shared_public_archives = None

            app.router.lifespan_context = public_archive_lifespan
        app.add_middleware(GZipMiddleware, minimum_size=16384, compresslevel=4)
        return app
    if (config.http_allow_real_offline_export or config.http_allow_live_ep or access_token is not None) and (
        access_token is None or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", access_token)
    ):
        raise ConfigurationError("HTTP access requires a strong EP_HTTP_ACCESS_TOKEN.")
    if config.http_allow_live_ep and credential is None:
        raise ConfigurationError("Private live HTTP requires an authorized EP_TDIC_TOKEN.")
    if not config.http_allow_live_ep:
        credential = None
    proxy_hosts = []
    for origin in config.http_trusted_proxy_origins:
        authority = urlsplit(origin).netloc
        proxy_hosts.append(authority)
        if urlsplit(origin).port is None:
            proxy_hosts.append(f"{authority}:443")
    security = TransportSecuritySettings(
        allowed_hosts=["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*", *proxy_hosts],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*", *config.http_trusted_proxy_origins],
    )
    if config.http_public_test:
        security = TransportSecuritySettings(
            allowed_hosts=["159.226.170.75:30765", "159.226.170.75", "127.0.0.1:*", "localhost:*"],
            allowed_origins=["http://159.226.170.75:30765", "http://159.226.170.75",
                             "http://127.0.0.1:*", "http://localhost:*"],
        )
    manager = StreamableHTTPSessionManager(
        app=SessionServer(config, credential),
        security_settings=security,
        json_response=True,
        max_sessions=16,
        session_idle_timeout=300,
        max_request_body_size=1024 * 1024,
    )

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with manager.run():
            yield

    app = Starlette(
        routes=[Route("/mcp", manager.asgi_app, methods=["GET", "POST", "DELETE"])],
        lifespan=lifespan,
    )
    app.add_middleware(GZipMiddleware, minimum_size=16384, compresslevel=4)
    if config.http_public_test:
        app.add_middleware(PublicTestGuard, networks=config.http_allowed_network)
    if access_token is not None:
        app.add_middleware(AccessTokenMiddleware, token=access_token)
    return app


async def serve_http(config: ServerConfig, *, credential: EPCredential | None = None) -> None:
    """Run the MCP endpoint on the configured listener with a single process."""
    cert = os.environ.get("EP_HTTP_TLS_CERT")
    key = os.environ.get("EP_HTTP_TLS_KEY")
    token = os.environ.pop("EP_HTTP_ACCESS_TOKEN", None)
    if config.personal_http and "EP_TDIC_TOKEN" in os.environ:
        raise ConfigurationError("Personal HTTP sessions cannot use EP_TDIC_TOKEN.")
    if bool(cert) != bool(key) or (config.personal_http and not cert):
        raise ConfigurationError("Configure both EP_HTTP_TLS_CERT and EP_HTTP_TLS_KEY for HTTPS.")
    if config.http_public_test:
        if cert or key or token is not None or "EP_TDIC_TOKEN" in os.environ or credential is not None:
            raise ConfigurationError("Do not configure TLS or credentials on the public HTTP test listener.")
    elif config.http_bind_host == "0.0.0.0" and not (cert and (token or config.personal_http)):
        raise ConfigurationError("Non-loopback listeners require native TLS and authentication.")
    server = uvicorn.Server(
        uvicorn.Config(
            create_http_app(config, access_token=token, credential=credential),
            ssl_certfile=cert or None,
            ssl_keyfile=key or None,
            host=config.http_bind_host,
            port=config.http_port,
            access_log=False,
            log_config=None,
            proxy_headers=False,
            ws="none",
        )
    )
    await server.serve()
