"""Bounded read-only transport. Construct one client per provider and event loop."""

import asyncio
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Annotated, Literal, Self

import httpx
from pydantic import Field, JsonValue

from ep_mcp.models import Positive, Record


class HttpPolicy(Record):
    connect_seconds: Positive = 5
    read_seconds: Positive = 15
    total_seconds: Positive = 45
    retries: Annotated[int, Field(ge=0, le=5)] = 2
    interval_seconds: Annotated[float, Field(ge=0)] = 1
    after_response_seconds: Annotated[float, Field(ge=0)] = 0
    backoff_seconds: Positive = 0.5
    max_bytes: Annotated[int, Field(gt=0)] = 2_000_000


@dataclass(frozen=True)
class ArchiveResponse:
    body: bytes
    status: int
    content_type: str
    location: str | None = None


class ArchiveHTTPError(Exception):
    """Safe failure metadata without URLs, response text or request headers."""

    def __init__(
        self,
        kind: Literal["timeout", "network", "http", "oversize", "rate_limit"],
        attempts: int,
        retryable: bool,
        status: int | None = None,
        retry_after: float | None = None,
        *,
        phase: Literal["connect", "read"] | None = None,
    ):
        super().__init__(kind)
        self.kind = kind
        self.attempts = attempts
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after
        self.phase = phase


class ArchiveResponseFormatError(ValueError):
    """The provider returned a page in place of the requested wire format."""


def _retry_after(header: str | None, now: float) -> float | None:
    if header is None:
        return None
    header = header.strip()
    if header.isascii() and header.isdigit():
        delay = float(header)
        return delay if math.isfinite(delay) else None
    try:
        stamp = parsedate_to_datetime(header)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return max(0.0, stamp.timestamp() - now)
    except (ValueError, TypeError, OverflowError):
        return None


class ArchiveHTTP:
    def __init__(
        self,
        base_url: str,
        policy: HttpPolicy,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        accept_cookies: bool = True,
        trust_env: bool = True,
        clock: Callable[[], float] = time.monotonic,
        wall_time: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.policy = policy
        self.client = httpx.AsyncClient(
            base_url=base_url,
            transport=transport,
            verify=True,
            follow_redirects=False,
            trust_env=trust_env,
            headers={"Accept-Encoding": "identity"},
            cookies=None
            if accept_cookies
            else CookieJar(policy=DefaultCookiePolicy(allowed_domains=())),
            timeout=httpx.Timeout(policy.read_seconds, connect=policy.connect_seconds),
        )
        self.clock, self.wall_time, self.sleep = clock, wall_time, sleep
        self._next = -math.inf
        self._lock = asyncio.Lock()
        self._serial = asyncio.Lock()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.client.aclose()

    async def _slot(self, deadline: float, attempts: int) -> None:
        while True:
            async with self._lock:
                now = self.clock()
                delay = self._next - now
                if now >= deadline:
                    raise ArchiveHTTPError("timeout", attempts, True)
                if delay <= 0:
                    self._next = now + self.policy.interval_seconds
                    return
                if self._next >= deadline:
                    raise ArchiveHTTPError(
                        "rate_limit", attempts, True, retry_after=delay
                    )
            await self.sleep(delay)

    @asynccontextmanager
    async def _turn(self, deadline: float, attempts: int) -> AsyncIterator[None]:
        """Optionally serialize complete responses and space the following attempt."""
        pause = self.policy.after_response_seconds
        async with self._serial if pause else nullcontext():
            await self._slot(deadline, attempts)
            try:
                yield
            finally:
                if pause:
                    self._next = max(self._next, self.clock() + pause)

    async def get(
        self,
        path: str,
        params: Mapping[str, str] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        xml_response: bool = False,
        prefix_bytes: int | None = None,
    ) -> bytes:
        return (
            await self.get_response(
                path,
                params,
                headers=headers,
                xml_response=xml_response,
                prefix_bytes=prefix_bytes,
            )
        ).body

    async def get_response(
        self,
        path: str,
        params: Mapping[str, str] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        xml_response: bool = False,
        prefix_bytes: int | None = None,
    ) -> ArchiveResponse:
        return await self._response(
            "GET",
            path,
            params,
            headers=headers,
            xml_response=xml_response,
            prefix_bytes=prefix_bytes,
        )

    async def post_json(
        self,
        path: str,
        body: Mapping[str, JsonValue],
        *,
        headers: Mapping[str, str] | None = None,
    ) -> ArchiveResponse:
        """Run a documented read-only JSON query via POST."""
        return await self._response("POST", path, headers=headers, json_body=body)

    async def post_form(self, path: str, fields: Mapping[str, str]) -> ArchiveResponse:
        """Run a documented read-only form query via POST."""
        return await self._response("POST", path, form_body=fields)

    async def submit_tap_job(self, path: str, fields: Mapping[str, str]) -> ArchiveResponse:
        """Submit a read-only TAP job once and return its redirect without following it."""
        return await self._response("POST", path, form_body=fields, tap_job=True)

    async def _response(
        self,
        method: Literal["GET", "POST"],
        path: str,
        params: Mapping[str, str] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        xml_response: bool = False,
        prefix_bytes: int | None = None,
        json_body: Mapping[str, JsonValue] | None = None,
        form_body: Mapping[str, str] | None = None,
        tap_job: bool = False,
    ) -> ArchiveResponse:
        """Read one relative resource, respecting a shared start interval and cooldown."""
        url = httpx.URL(path)
        if url.scheme or url.host or path.startswith("//"):
            raise ValueError("expected a provider-relative path")
        if prefix_bytes is not None and not 0 < prefix_bytes <= self.policy.max_bytes:
            raise ValueError("invalid prefix byte budget")
        request_headers = dict(headers or {})
        if prefix_bytes:
            request_headers["Range"] = f"bytes=0-{prefix_bytes - 1}"
        attempts = 0
        deadline = self.clock() + self.policy.total_seconds
        try:
            async with asyncio.timeout(self.policy.total_seconds):
                while True:
                    async with self._turn(deadline, attempts):
                        attempts += 1
                        try:
                            async with self.client.stream(
                                method,
                                path,
                                params=params,
                                headers=request_headers,
                                json=json_body,
                                data=form_body,
                            ) as response:
                                status = response.status_code
                                if tap_job and status == 303:
                                    return ArchiveResponse(b"", status, "", response.headers.get("Location"))
                                if 200 <= status < 300:
                                    if response.headers.get(
                                        "content-encoding", "identity"
                                    ).strip().lower() != "identity":
                                        raise ArchiveHTTPError(
                                            "http", attempts, False, status
                                        )
                                    media = (
                                        response.headers.get("content-type", "")
                                        .partition(";")[0]
                                        .strip()
                                        .lower()
                                    )
                                    if (
                                        xml_response
                                        and media
                                        and not (
                                            media in {"text/xml", "application/xml"}
                                            or media.endswith("+xml")
                                        )
                                    ):
                                        detail = (
                                            "Expected VOTable XML, received text/html."
                                            if media == "text/html"
                                            else "Expected VOTable XML."
                                        )
                                        raise ArchiveResponseFormatError(detail)
                                    data = bytearray()
                                    async for chunk in response.aiter_bytes():
                                        if (
                                            prefix_bytes
                                            and len(data) + len(chunk) >= prefix_bytes
                                        ):
                                            data.extend(
                                                chunk[: prefix_bytes - len(data)]
                                            )
                                            return ArchiveResponse(
                                                bytes(data), status, media
                                            )
                                        if (
                                            len(data) + len(chunk)
                                            > self.policy.max_bytes
                                        ):
                                            raise ArchiveHTTPError(
                                                "oversize", attempts, False, status
                                            )
                                        data.extend(chunk)
                                    return ArchiveResponse(bytes(data), status, media)
                                retryable = status in (408, 429, 500, 502, 503, 504)
                                after = _retry_after(
                                    response.headers.get("Retry-After"),
                                    self.wall_time(),
                                )
                                if retryable and after is not None:
                                    self._next = max(self._next, self.clock() + after)
                                failure = ArchiveHTTPError(
                                    "http", attempts, retryable, status, after
                                )
                        except httpx.ConnectTimeout:
                            failure = ArchiveHTTPError("timeout", attempts, True, phase="connect")
                        except httpx.ReadTimeout:
                            failure = ArchiveHTTPError("timeout", attempts, True, phase="read")
                        except httpx.TimeoutException:
                            failure = ArchiveHTTPError("timeout", attempts, True)
                        except httpx.ConnectError:
                            failure = ArchiveHTTPError("network", attempts, True, phase="connect")
                        except httpx.ReadError:
                            failure = ArchiveHTTPError("network", attempts, True, phase="read")
                        except httpx.TransportError:
                            failure = ArchiveHTTPError("network", attempts, True)
                    if tap_job or not failure.retryable or attempts > self.policy.retries:
                        raise failure
                    delay = max(
                        self.policy.backoff_seconds * 2 ** (attempts - 1),
                        failure.retry_after or 0,
                    )
                    if self.clock() + delay >= deadline:
                        raise failure
                    await self.sleep(delay)
        except TimeoutError:
            raise ArchiveHTTPError("timeout", attempts, True) from None
