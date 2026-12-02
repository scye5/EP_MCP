import asyncio
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx
import pytest

from ep_mcp.adapters.gaia import GaiaProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.providers import CatalogueProvider
from ep_mcp.models.archive import Cone, EquatorialPosition

DATA = (Path(__file__).parents[1] / "fixtures/gaia/synthetic.xml").read_bytes()
REGION = Cone(
    center=EquatorialPosition(ra_deg=10, dec_deg=0, frame="ICRS"),
    radius=60,
    unit="arcsec",
)


def provider(handler, **kw):
    return GaiaProvider(
        transport=httpx.MockTransport(handler),
        policy=HttpPolicy(retries=1, backoff_seconds=0.001, interval_seconds=0),
        **kw,
    )


def test_common_cone_and_astrometry():
    def handle(req):
        assert req.url.path.endswith("/tap/sync")
        assert "CONTAINS" in req.url.params["QUERY"]
        return httpx.Response(200, content=DATA)

    async def run():
        async with provider(handle) as gaia:
            common: CatalogueProvider = gaia
            return await common.cone_search(REGION)

    result = asyncio.run(run())
    assert result.outcome.status == "ok"
    near, fast, poor, missing = result.items
    assert near.name == "Gaia DR3 9007199254740993"
    assert near.object_type == "SOLAR_LIKE" and near.separation_arcsec == pytest.approx(
        0
    )
    assert (near.original["parallax"], near.original["parallax_error"]) == (100, 0.2)
    assert near.original["r_med_geo"] == 10.02
    assert fast.separation_arcsec == pytest.approx(36)
    assert (poor.original["parallax"], poor.original["ruwe"]) == (-0.3, 8)
    assert (
        poor.original["r_lo_geo"]
        < poor.original["r_med_geo"]
        < poor.original["r_hi_geo"]
    )
    assert (
        missing.original["parallax"] is None and missing.original["r_med_geo"] is None
    )
    assert missing.provenance[0].release == "DR3"


def test_epoch_motion_enters_cone():
    def handle(req):
        assert "0.011" in req.url.params["QUERY"]  # 41 arcsec discovery radius
        return httpx.Response(200, content=DATA)

    async def run():
        async with provider(handle) as gaia:
            return await gaia.cone_search(
                REGION.model_copy(update={"radius": 1}),
                epoch_jyear=2026,
                motion_padding_arcsec=40,
            )

    result = asyncio.run(run())
    assert len(result.items) == 2 and result.outcome.status == "partial"
    fast = result.items[1]
    assert fast.original["ra"] == 9.99 and fast.separation_arcsec < 0.001
    assert fast.localization.reference_epoch.value == "2026"
    assert "missing proper motion" in result.warnings[0]


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("empty", "empty"),
        ("overflow", "partial"),
        ("network", "unavailable"),
        ("http", "unavailable"),
        ("service", "unavailable"),
        ("truncated", "partial"),
        ("unit", "partial"),
        ("limit", "partial"),
    ],
)
def test_outcomes(mode, expected):
    calls = []

    def handle(req):
        calls.append(req)
        if mode == "network":
            raise httpx.ConnectError("offline")
        data = DATA
        if mode == "http":
            return httpx.Response(503)
        if mode == "service":
            data = data.replace(b'value="OK"', b'value="ERROR"')
        if mode == "overflow":
            data = data.replace(b'value="OK"', b'value="OVERFLOW"')
        if mode == "unit":
            data = data.replace(b'unit="deg"', b'unit="rad"')
        if mode == "truncated":
            data = data[:-30]
        if mode == "empty":
            root = ET.fromstring(data)
            root.find(".//TABLEDATA").clear()
            data = ET.tostring(root)
        return httpx.Response(200, content=data)

    async def run():
        async with provider(handle, limit=1 if mode == "limit" else 50) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert result.outcome.status == expected
    assert len(calls) == (2 if mode in ("network", "http") else 1)
    assert result.truncated == (mode in ("overflow", "limit"))
    if mode in ("network", "http", "service"):
        assert mode in result.outcome.detail.lower()


@pytest.mark.parametrize("name", ["Gaia DR3 9007199254740993", "Synthetic O'Brien"])
def test_exact_names(name):
    def handle(req):
        if "simbad" in req.url.host:
            assert "O''Brien" in req.url.params["QUERY"]
            return httpx.Response(
                200,
                content=b'<VOTABLE><RESOURCE type="results"><INFO name="QUERY_STATUS" value="OK"/><TABLE><FIELD name="id"/><DATA><TABLEDATA><TR><TD>Gaia DR3 9007199254740993</TD></TR></TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>',
            )
        assert "IN (9007199254740993)" in req.url.params["QUERY"]
        root = ET.fromstring(DATA)
        body = root.find(".//TABLEDATA")
        del body[1:]
        return httpx.Response(200, content=ET.tostring(root))

    async def run():
        async with provider(handle) as gaia:
            return await gaia.resolve_name(name)

    result = asyncio.run(run())
    assert result.outcome.status == "ok" and result.items[0].separation_arcsec is None
    assert len(result.evidence) == (1 if name.startswith("Gaia") else 2)


def test_aip_projection_preserves_reported_covariance():
    from ep_mcp.adapters.gaia import AIP_UNITS

    fields = "".join(
        f'<FIELD name="{key}" unit="{unit}"/>' for key, unit in AIP_UNITS.items()
    )
    values = {
        "source_id": "123",
        "ref_epoch": "2016",
        "ra": "10",
        "dec": "0",
        "ra_error": "0.08",
        "dec_error": "0.04",
        "ra_dec_corr": "-0.2",
    }
    cells = "".join(f"<TD>{values.get(k, '')}</TD>" for k in AIP_UNITS)
    data = f'<VOTABLE><RESOURCE type="results"><INFO name="QUERY_STATUS" value="OK"/><TABLE>{fields}<DATA><TABLEDATA><TR>{cells}</TR></TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>'

    def handle(req):
        assert (
            req.url.host == "gaia.aip.de"
            and "external.gaiaedr3_distance" not in req.url.params["QUERY"]
        )
        return httpx.Response(200, text=data)

    async def run():
        async with provider(handle, archive="aip") as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    (item,) = result.items
    assert item.original["ra_dec_corr"] == -0.2 and item.original["ra_error"] == 0.08
    assert (
        item.original["units"]["dec_error"] == "mas"
        and item.localization.radius_arcsec is None
    )
