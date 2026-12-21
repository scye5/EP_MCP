"""Session-isolated Streamable HTTP transport for synthetic EP and public archives."""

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
from starlette.routing import Route

from ep_mcp.config import ServerConfig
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


def create_http_app(config: ServerConfig) -> Starlette:
    """Expose the test service on /mcp using bounded stateful sessions."""
    config = ServerConfig.model_validate({**config.model_dump(), "transport": "streamable-http"})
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

    return Starlette(
        routes=[Route("/mcp", manager.asgi_app, methods=["GET", "POST", "DELETE"])],
        lifespan=lifespan,
    )


async def serve_http(config: ServerConfig) -> None:
    """Run the loopback-only MCP endpoint with a single process."""
    server = uvicorn.Server(
        uvicorn.Config(
            create_http_app(config),
            host="127.0.0.1",
            port=config.http_port,
            access_log=False,
            log_config=None,
            proxy_headers=False,
        )
    )
    await server.serve()
