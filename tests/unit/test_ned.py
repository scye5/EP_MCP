"""Replay NED DBR benchmark extracts through the common catalogue interface."""

import asyncio
from pathlib import Path

import httpx
import pytest

from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.ned import NedProvider
from ep_mcp.adapters.providers import CatalogueProvider, report_capabilities
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    EquatorialPosition,
)
from ep_mcp.services.coordinates import transform

DATA = Path(__file__).parents[1] / "fixtures/ned"


def region(empty=False):
    return Cone(
        center=EquatorialPosition(
            ra_deg=13.12345 if empty else 182.63575,
            dec_deg=-52.54321 if empty else 39.40573,
            frame="FK5_J2000",
        ),
        radius=0.06 if empty else 6,
        unit="arcsec",
    )


def client(handler):
    return NedProvider(
        limit=5,
        transport=httpx.MockTransport(handler),
        policy=HttpPolicy(retries=1, interval_seconds=0, backoff_seconds=0.001),
    )


@pytest.mark.parametrize(
    "filename,name,kind,z,activity",
    [
        ("name", "NGC 4151", "G", 0.00332563402912558, "Sy 1"),
        ("quasar", "3C 273", "QSO", 0.158338994, "Flat-Spectrum Radio Source"),
        ("normal", "M 33", "G", -0.000597680145776049, None),
        ("cluster", "Abell 1656", "GClstr", 0.023997, None),
    ],
)
def test_name_benchmark(filename, name, kind, z, activity):
    def handler(req):
        assert req.url.path == "/NED::API/OverviewOfObject"
        assert dict(req.url.params) == {"TARGET": name}
        return httpx.Response(200, content=(DATA / f"{filename}.xml").read_bytes())

    async def run():
        async with client(handler) as provider:
            return await provider.resolve_name(name)

    result = asyncio.run(run())
    assert result.outcome.status == "ok" and len(result.items) == 1
    assert (
        ArchiveQueryResult[Counterpart].model_validate_json(result.model_dump_json())
        == result
    )
    row = result.items[0]
    assert (row.object_type, row.redshift, row.classifications.get("activity")) == (
        kind,
        z,
        activity,
    )
    assert row.references["redshift"] and row.references["position"]
    assert row.redshift_frame == "heliocentric" and row.redshift_error >= 0
    assert row.aliases and row.separation_arcsec is None
    assert row.provenance[0].response_sha256 == result.evidence[0].response_sha256
    if filename == "normal":
        assert row.classifications["morphology"] == "SA(s)cd"
    if activity:
        assert row.references["activity"]


@pytest.mark.parametrize("empty", [False, True])
def test_catalogue_protocol(empty):
    cone = region(empty)

    def handler(req):
        assert req.url.path == "/NED::API/ConeSearchByPosition"
        p = req.url.params
        assert (p["EQUINOX"], p["CSYS"], p["MAXREC"]) == ("J2000", "Equatorial", "6")
        assert float(p["RADIUS"]) == pytest.approx(cone.radius / 60)
        assert float(p["LON"][:-1]) == pytest.approx(cone.center.ra_deg)
        assert float(p["LAT"][:-1]) == pytest.approx(cone.center.dec_deg)
        return httpx.Response(
            200, content=(DATA / ("empty.xml" if empty else "cone.xml")).read_bytes()
        )

    async def query(provider: CatalogueProvider):
        assert report_capabilities([provider])[0].provider == "NED"
        return await provider.cone_search(
            cone.model_copy(update={"center": transform(cone.center, "ICRS")})
        )

    async def run():
        async with client(handler) as provider:
            return await query(provider)

    result = asyncio.run(run())
    assert result.outcome.coverage == "unknown"
    assert result.total_count == (0 if empty else 15)
    assert result.returned_count == (0 if empty else 5)
    assert result.query_limit == 5 and result.query_complete == empty
    assert not result.pagination_supported
    if empty:
        assert (
            result.outcome.status == "empty"
            and not result.items
            and not result.truncated
        )
    else:
        assert (
            result.outcome.status == "partial"
            and result.truncated
            and len(result.items) == 5
        )
        assert not result.warnings
        for row in result.items:
            assert row.separation_arcsec == pytest.approx(
                float(row.original["sep"]) * 60, abs=0.0001
            )
            assert row.name == row.original["prefname"]
        assert result.items[0].redshift is None


@pytest.mark.parametrize(
    "failure,status,attempts,detail",
    [
        ("timeout", "unavailable", 2, "timeout"),
        ("network", "unavailable", 2, "network"),
        ("http", "unavailable", 2, "503"),
        ("service", "unavailable", 1, "NED service error"),
        ("broken", "partial", 1, "Incomplete"),
        ("count", "partial", 1, "counts"),
        ("units", "partial", 1, "units"),
        ("row", "partial", 1, None),
    ],
)
def test_invalid_responses(failure, status, attempts, detail):
    requests = []

    def handler(req):
        requests.append(req)
        if failure == "timeout":
            raise httpx.ReadTimeout("fixture")
        if failure == "network":
            raise httpx.ConnectError("fixture")
        if failure == "http":
            return httpx.Response(503)
        data = (DATA / "name.xml").read_bytes()
        if failure == "service":
            data = (DATA / "unknown.xml").read_bytes()
        if failure == "broken":
            data = data[:300]
        if failure == "count":
            data = data.replace(b'nrows="1"', b'nrows="0"')
        if failure == "units":
            data = data.replace(b'unit="deg"', b'unit="rad"')
        if failure == "row":
            data = data.replace(b"<TD>182.635755</TD>", b"<TD>nan</TD>")
        return httpx.Response(200, content=data)

    async def run():
        async with client(handler) as provider:
            return await provider.resolve_name("NGC 4151")

    result = asyncio.run(run())
    assert (
        len(requests) == attempts
        and result.outcome.status == status
        and not result.items
    )
    if detail:
        assert detail in result.outcome.detail
    else:
        assert result.warnings


def test_invalid_inputs_do_not_request():
    def handler(req):
        pytest.fail("unexpected archive request")

    async def run():
        async with client(handler) as provider:
            for name in (" ", "a\nb", "x" * 257):
                assert (
                    await provider.resolve_name(name)
                ).outcome.status == "invalid_input"
            wide = Cone(center=region().center, radius=2, unit="deg")
            assert (await provider.cone_search(wide)).outcome.status == "invalid_input"

    asyncio.run(run())


def test_serializes_queries_and_waits_after_each_response():
    now = 0.0
    starts = []

    async def delay(seconds):
        nonlocal now
        now += seconds
        await asyncio.sleep(0)

    async def handler(req):
        starts.append(now)
        await delay(3)
        return httpx.Response(200, content=(DATA / "name.xml").read_bytes())

    async def run():
        async with client(handler) as provider:
            provider.http.clock = lambda: now
            provider.http.sleep = delay
            results = await asyncio.gather(
                *(provider.resolve_name("NGC 4151") for _ in range(2))
            )
            assert all(r.outcome.status == "ok" for r in results)

    asyncio.run(run())
    assert starts == [0, 4]
