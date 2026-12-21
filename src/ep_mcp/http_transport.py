"""Session-isolated Streamable HTTP for offline EP and public archives."""

import hmac
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from ep_mcp.config import ConfigurationError, ServerConfig
from ep_mcp.server import open_server


class SessionServer(Server[object, types.ClientRequest]):
    """Create an independent EP service for each SDK-managed session."""

    def __init__(self, config: ServerConfig) -> None:
        super().__init__("ep-mcp")
        self.config = config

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
        async with open_server(self.config) as server:
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
                raise_exceptions=raise_exceptions,
                stateless=stateless,
            )


class AccessTokenMiddleware:
    """Authorize every HTTP request before allocating or accessing an MCP session."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token.encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            values = [value for name, value in scope["headers"] if name == b"x-ep-mcp-access-token"]
            if len(values) != 1 or not hmac.compare_digest(values[0], self.token):
                await PlainTextResponse("Unauthorized", status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_http_app(config: ServerConfig, *, access_token: str | None = None) -> Starlette:
    """Expose the test service on /mcp using bounded stateful sessions."""
    config = ServerConfig.model_validate({**config.model_dump(), "transport": "streamable-http"})
    if (config.http_allow_real_offline_export or access_token is not None) and (
        access_token is None or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", access_token)
    ):
        raise ConfigurationError("HTTP access requires a strong EP_HTTP_ACCESS_TOKEN.")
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
    manager = StreamableHTTPSessionManager(
        app=SessionServer(config),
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
    if access_token is not None:
        app.add_middleware(AccessTokenMiddleware, token=access_token)
    return app


async def serve_http(config: ServerConfig) -> None:
    """Run the loopback-only MCP endpoint with a single process."""
    server = uvicorn.Server(
        uvicorn.Config(
            create_http_app(config, access_token=os.environ.pop("EP_HTTP_ACCESS_TOKEN", None)),
            host="127.0.0.1",
            port=config.http_port,
            access_log=False,
            log_config=None,
            proxy_headers=False,
        )
    )
    await server.serve()
