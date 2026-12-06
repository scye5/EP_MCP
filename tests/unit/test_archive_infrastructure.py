"""Offline contract, geometry, cache and transport tests for archive adapters."""

import asyncio
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Epoch, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    EquatorialPosition,
    EventRecord,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
)
from ep_mcp.repositories.cache import (
    CacheError,
    CacheKey,
    CachePolicy,
    MemoryCache,
    cached_read,
    cached_write,
)
from ep_mcp.services.coordinates import radius_in, separation_arcsec, transform


def test_normalized_records():
    evidence = Provenance(
        evidence_id="synthetic-1",
        provider="fixture",
        record_id="1",
        retrieved_at="2000-01-01T01:00:00+01:00",
        field_locator="row1",
        extraction_method="invented fixture",
    )
    assert evidence.retrieved_at == datetime(2000, 1, 1, tzinfo=UTC)
    args = {"provenance": [evidence]}
    counterpart = Counterpart(**args)
    assert counterpart.localization is None
    event = EventRecord(**args, epoch=Epoch(value="50000", format="mjd", scale="TT"))
    assert event.epoch.scale == "TT" and event.event_type is None
    row = XRayMeasurement(
        **args,
        kind="upper_limit",
        quantity="count_rate",
        measurement={"value": 0, "unit": "ct/s"},
    )
    assert row.band is row.confidence is None
    assert row.quantity == "count_rate" and row.measurement.value == 0
    outcome = ProviderOutcome(
        provider="fixture", operation="test", status="ok", query={}
    )
    for obj in [counterpart, row, event]:
        schema = ArchiveQueryResult[type(obj)]
        result = schema(request_id="req", outcome=outcome, items=[obj])
        assert schema.model_validate_json(result.model_dump_json()) == result
    for bad in [{}, {"provenance": []}]:
        with pytest.raises(ValidationError):
            Counterpart(**bad)
    for measurement in [
        {"value": 1},
        {"unit": "ct/s"},
        {"value": float("nan"), "unit": "ct/s"},
    ]:
        with pytest.raises(ValidationError):
            XRayMeasurement(
                **args, kind="detection", quantity="count_rate", measurement=measurement
            )
    unavailable = outcome.model_copy(update={"status": "unavailable"})
    with pytest.raises(ValidationError):
        ArchiveQueryResult[EventRecord](
            request_id="q", outcome=unavailable, items=[event]
        )
    assert (
        ArchiveQueryResult[EventRecord](
            request_id="q", outcome=unavailable
        ).outcome.coverage
        == "unknown"
    )
    cap = ProviderCapabilities(
        provider="fixture", operations=("cone_search",), max_rows=10
    )
    assert cap.release is None and cap.model_dump(mode="json")["operations"] == [
        "cone_search"
    ]
    with pytest.raises(ValidationError):
        TimeWindow(start="2020-01-02T00:00Z", end="2020-01-01T00:00Z")


def position(ra, dec, frame="ICRS"):
    return EquatorialPosition(ra_deg=ra, dec_deg=dec, frame=frame)


def test_geometry():
    first = position(359.99, 0)
    cone = Cone(center=first, radius=1, unit="arcmin")
    assert radius_in(cone, "arcsec") == 60
    assert radius_in(cone, "deg") == pytest.approx(1 / 60)
    assert separation_arcsec(first, position(0.01, 0)) == pytest.approx(72)
    assert separation_arcsec(position(0, 90), position(180, 90)) < 1e-8
    fk5 = transform(first, "FK5_J2000")
    assert fk5.frame == "FK5_J2000" and abs(fk5.ra_deg - first.ra_deg) > 1e-8
    assert separation_arcsec(fk5, first) < 1e-6
    for ra, dec in [(360, 0), (-1, 0), (0, -91), (float("nan"), 90)]:
        with pytest.raises(ValidationError):
            position(ra, dec)
    for r in [0, float("inf"), 181]:
        with pytest.raises(ValidationError):
            Cone(center=first, radius=r, unit="deg")


class Clock:
    now = 0.0

    def time(self):
        return self.now

    async def sleep(self, delay):
        self.now += delay
        await asyncio.sleep(0)


def test_cache():
    clock = Clock()
    cache = MemoryCache(CachePolicy(ttl_seconds=2, max_entries=1), clock=clock.time)
    key = CacheKey(
        provider="fixture",
        release="r1",
        operation="history",
        query={"x": 1, "band": [1, 2]},
    )
    same = key.model_copy(update={"query": {"band": [1, 2], "x": 1}})
    other = key.model_copy(update={"release": "r2"})
    warnings = []
    assert cached_read(cache, key, warnings) is None
    cached_write(cache, key, b"", warnings)
    assert cached_read(cache, same, warnings) == b""
    clock.now = 2
    assert cache.get(key) is None
    cache.put(key, b"first")
    cache.put(other, b"second")
    assert cache.get(key) is None and cache.get(other) == b"second" and not warnings

    class Broken:
        def get(self, key):
            raise CacheError()

        def put(self, key, value):
            raise CacheError()

    assert cached_read(Broken(), key, warnings) is None
    cached_write(Broken(), key, b"data", warnings)
    assert warnings == ["cache read unavailable", "cache write unavailable"]


@pytest.mark.parametrize(
    ("header", "delay"),
    [
        ("3", 3),
        ("Thu, 01 Jan 1970 00:00:04 GMT", 4),
        ("invalid", 1),
        ("9" * 400, 1),
    ],
)
def test_retry_then_rate_limit(header, delay):
    clock = Clock()
    starts = []

    def handle(request):
        starts.append(clock.now)
        if len(starts) == 1:
            return httpx.Response(429, headers={"Retry-After": header})
        return httpx.Response(200, content=b"ok")

    async def run():
        async with ArchiveHTTP(
            "https://fixture.invalid",
            HttpPolicy(),
            transport=httpx.MockTransport(handle),
            clock=clock.time,
            wall_time=lambda: 0,
            sleep=clock.sleep,
        ) as client:
            assert await client.get("test") == b"ok"
            await asyncio.gather(client.get("a"), client.get("b"))

    asyncio.run(run())
    assert starts == [0, delay, delay + 1, delay + 2]


@pytest.mark.parametrize(
    ("response", "kind", "attempts", "retryable"),
    [
        (400, "http", 1, False),
        (503, "http", 2, True),
        ("timeout", "timeout", 2, True),
        ("network", "network", 2, True),
        (200, "oversize", 1, False),
    ],
)
def test_http_failures(response, kind, attempts, retryable):
    def handle(req):
        if response == "timeout":
            raise httpx.ReadTimeout("test")
        if response == "network":
            raise httpx.ConnectError("test")
        return httpx.Response(response, content=b"abc")

    clock = Clock()

    async def run():
        async with ArchiveHTTP(
            "https://fixture.invalid",
            HttpPolicy(retries=1, max_bytes=2),
            transport=httpx.MockTransport(handle),
            clock=clock.time,
            sleep=clock.sleep,
        ) as client:
            with pytest.raises(ArchiveHTTPError) as err:
                await client.get("path")
            assert (err.value.kind, err.value.attempts, err.value.retryable) == (
                kind,
                attempts,
                retryable,
            )

    asyncio.run(run())


def test_unexpected_content_encoding_is_rejected_before_reading():
    class UnreadBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            pytest.fail("unexpected compressed response was read")
            yield b""

    def handle(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(
            200, headers={"Content-Encoding": "gzip"}, stream=UnreadBody()
        )

    async def run():
        async with ArchiveHTTP(
            "https://fixture.invalid",
            HttpPolicy(),
            transport=httpx.MockTransport(handle),
        ) as client:
            with pytest.raises(ArchiveHTTPError) as error:
                await client.get("path")
            assert not error.value.retryable

    asyncio.run(run())


def test_retry_after_exceeds_budget():
    clock = Clock()

    def handle(req):
        return httpx.Response(503, headers={"Retry-After": "120"})

    async def run():
        async with ArchiveHTTP(
            "https://fixture.invalid",
            HttpPolicy(total_seconds=5),
            transport=httpx.MockTransport(handle),
            clock=clock.time,
            sleep=clock.sleep,
        ) as client:
            with pytest.raises(ArchiveHTTPError) as first:
                await client.get("path")
            assert (
                first.value.status,
                first.value.retry_after,
                first.value.attempts,
            ) == (503, 120, 1)
            with pytest.raises(ArchiveHTTPError) as second:
                await client.get("other")
            assert second.value.kind == "rate_limit" and second.value.attempts == 0

    asyncio.run(run())


def test_capability_report_and_nondetection():
    from ep_mcp.adapters.providers import report_capabilities

    class SyntheticArchive:
        def capabilities(self):
            return ProviderCapabilities(
                provider="synthetic", operations=("query_history",)
            )

    assert report_capabilities([]) == []
    assert report_capabilities([SyntheticArchive()])[0].operations == ("query_history",)
    outcome = ProviderOutcome(
        provider="synthetic", operation="query_history", query={}, status="nondetection"
    )
    evidence = Provenance(
        evidence_id="synthetic",
        provider="synthetic",
        record_id="a",
        retrieved_at="2000-01-01T00:00Z",
        field_locator="limit",
        extraction_method="test",
    )
    row = XRayMeasurement(
        kind="upper_limit",
        quantity="count_rate",
        measurement={"value": 4, "unit": "ct/s"},
        provenance=[evidence],
    )
    schema = ArchiveQueryResult[XRayMeasurement]
    assert schema(request_id="req", outcome=outcome, items=[row]).items == [row]
    with pytest.raises(ValidationError):
        schema(
            request_id="req",
            outcome=outcome,
            items=[row.model_copy(update={"kind": "detection"})],
        )
