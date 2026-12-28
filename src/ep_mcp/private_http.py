"""Direct TLS only. Each personal MCP key owns one short-lived TDIC binding."""

import hashlib
import re
import secrets
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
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
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AuthenticatedTDIC, LiveEPError
from ep_mcp.config import ConfigurationError, ServerConfig
from ep_mcp.cloud_portal import portal

TTL = 3600
Factory = Callable[[EPCredential], StreamableHTTPSessionManager]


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


async def verify(credential: EPCredential) -> int:
    """Validate eligibility against TDIC without requesting candidate records."""
    async with AuthenticatedTDIC(
        credential.token,
        permissions=("WXT_ACCESS", "TA_TOOLS", "FXT_ACCESS", "FXT_VIEW"),
        denial_message="TDIC access denied",
        expires_at=credential.expires_at,
        policy=HttpPolicy(total_seconds=10, max_bytes=65536, retries=0),
    ) as client:
        await client.revalidate()
        return client.verified_identity


@dataclass
class Lease:
    manager: StreamableHTTPSessionManager
    deadline: float
    stop: anyio.Event


class PrivateEndpoint:
    def __init__(self, config: ServerConfig, factory: Factory):
        self.keys = read_keys(config.http_user_keys) if config.http_user_keys else None
        self.attempts: deque[tuple[float, str]] = deque()
        self.origins = set(config.http_trusted_proxy_origins)
        self.hosts = {origin.removeprefix("https://") for origin in self.origins}
        self.hosts.update(host + ":443" for host in list(self.hosts) if ":" not in host)
        self.networks = [ip_network(value) for value in config.http_allowed_network]
        self.factory = factory
        self.active: dict[str, Lease] = {}
        self.pending: set[str] = set()
        self.tasks: TaskGroup

    @asynccontextmanager
    async def lifespan(self, app: Starlette) -> AsyncIterator[None]:
        async with anyio.create_task_group() as tasks:
            self.tasks = tasks
            try:
                yield
            finally:
                tasks.cancel_scope.cancel()

    async def maintain(
        self, key: str, lease: Lease, *, task_status: TaskStatus[None]
    ) -> None:
        # Each binding owns its entire SDK session namespace, including resource reads.
        try:
            async with lease.manager.run():
                self.active[key] = lease
                task_status.started()
                with anyio.move_on_after(max(0, lease.deadline - monotonic())):
                    await lease.stop.wait()
        finally:
            if self.active.get(key) is lease:
                del self.active[key]

    async def bind(self, key: str, request: Request) -> int:
        if key in self.pending or key in self.active:
            return 409
        if len(self.pending) + len(self.active) >= 16:
            return 429
        if request.headers.getlist("content-type") != ["application/octet-stream"]:
            return 415
        self.pending.add(key)
        try:
            data = bytearray()
            with anyio.fail_after(10):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > 8192:
                        return 413
                    data.extend(chunk)
            if not re.fullmatch(rb"[!-~]+", data):
                return 400
            credential = EPCredential(
                SecretStr(data.decode("ascii")),
                datetime.now(UTC) + timedelta(seconds=TTL),
            )
            deadline = monotonic() + TTL
            credential = replace(credential, account_id=await verify(credential))
            lease = Lease(self.factory(credential), deadline, anyio.Event())
            await self.tasks.start(self.maintain, key, lease)
            return 204
        except LiveEPError as exc:
            return (
                403
                if exc.kind in ("authentication", "forbidden", "revoked", "expired")
                else 503
            )
        except TimeoutError:
            return 408
        finally:
            self.pending.discard(key)

    async def issue(self, peer: str, request: Request) -> Response:
        """Throttle before contacting TDIC. Only the new MCP secret leaves this endpoint."""
        now = monotonic()
        while self.attempts and self.attempts[0][0] <= now - 60:
            self.attempts.popleft()
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if len(self.attempts) >= 60 or sum(p == peer for _, p in self.attempts) >= 10:
            return Response(status_code=429, headers=headers)
        self.attempts.append((now, peer))
        secret = secrets.token_urlsafe(32)
        digest = hashlib.sha256(secret.encode("ascii")).hexdigest()
        status = await self.bind(digest, request)
        if status != 204:
            return Response(status_code=status, headers=headers)
        return Response(secret, media_type="text/plain", headers=headers)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = Headers(scope=scope)
        client = scope.get("client")
        try:
            peer = ip_address(client[0]) if client else None
        except ValueError:
            peer = None
        hosts = headers.getlist("host")
        origins = headers.getlist("origin")
        key = principal(headers)
        if (
            scope["scheme"] != "https"
            or not peer
            or (self.networks and not any(peer in net for net in self.networks))
            or len(hosts) != 1
            or hosts[0] not in self.hosts
            or (origins and (len(origins) != 1 or origins[0] not in self.origins))
            or scope["query_string"]
        ):
            status = 403
        elif self.keys is None and scope["path"] == "/authorize":
            if scope["method"] in ("GET", "HEAD"):
                await portal()(scope, receive, send)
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
        elif key is None or key not in (
            self.keys if self.keys is not None else self.active.keys()
        ):
            status = 401
        elif scope["path"] == "/tdic-session":
            if scope["method"] == "POST":
                status = await self.bind(key, Request(scope, receive))
            elif key in self.pending:
                status = 409
            else:
                old = self.active.pop(key, None)
                if old:
                    old.stop.set()
                status = 204
        else:
            lease = self.active.get(key)
            if lease is None or monotonic() >= lease.deadline:
                status = 403
            else:
                # Never pass the personal bearer credential to MCP handlers.
                clean = [
                    (k, v)
                    for k, v in scope["headers"]
                    if k.lower()
                    not in (b"authorization", b"x-ep-mcp-access-token", b"cookie")
                ]
                await lease.manager.asgi_app({**scope, "headers": clean}, receive, send)
                return
        await Response(status_code=status, headers={"Cache-Control": "no-store"})(
            scope, receive, send
        )


def private_app(config: ServerConfig, factory: Factory) -> Starlette:
    endpoint = PrivateEndpoint(config, factory)
    return Starlette(
        routes=[
            *(
                [Route("/authorize", endpoint, methods=["GET", "POST"])]
                if config.http_self_service
                else []
            ),
            Route(
                "/tdic-session",
                endpoint,
                methods=["DELETE"] if config.http_self_service else ["POST", "DELETE"],
            ),
            Route("/mcp", endpoint, methods=["POST", "GET", "DELETE"]),
        ],
        lifespan=endpoint.lifespan,
    )
