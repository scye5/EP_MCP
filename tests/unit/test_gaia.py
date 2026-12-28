import asyncio
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx
import pytest

from ep_mcp.adapters.gaia import SCREENING_UNITS, GaiaProvider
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


def esa_response(req, data=DATA):
    query = req.url.params["QUERY"]
    root = ET.fromstring(data)
    table = root.find(".//TABLE")
    body = root.find(".//TABLEDATA")
    if "g.source_id FROM gaiadr3.gaia_source AS g" in query:
        for field in table.findall("FIELD")[1:]:
            table.remove(field)
        for row in body:
            del row[1:]
    elif match := re.search(r"g\.source_id IN \(([\d, ]+)\)", query):
        source_ids = {source.strip() for source in match[1].split(",")}
        for row in list(body):
            if row[0].text not in source_ids:
                body.remove(row)
    return httpx.Response(200, content=ET.tostring(root))


def test_common_cone_and_astrometry():
    queries = []

    def handle(req):
        assert req.url.path.endswith("/tap/sync")
        queries.append(req.url.params["QUERY"])
        return esa_response(req, DATA.replace(b"mas/yr", b"mas.yr**-1"))

    async def run():
        async with provider(handle) as gaia:
            common: CatalogueProvider = gaia
            return await common.cone_search(REGION)

    result = asyncio.run(run())
    assert result.outcome.status == "ok"
    cone, joined = queries
    assert "CONTAINS" in cone and "JOIN" not in cone
    assert "external.gaiaedr3_distance" in joined and " IN (" in joined
    assert all(query.endswith("ORDER BY g.source_id") for query in queries)
    assert len(result.evidence) == 2
    near, fast, poor, missing = result.items
    assert near.name == "Gaia DR3 9007199254740993"
    assert near.object_type == "SOLAR_LIKE" and near.separation_arcsec == pytest.approx(
        0
    )
    assert (near.original["parallax"], near.original["parallax_error"]) == (100, 0.2)
    assert near.original["r_med_geo"] == 10.02
    assert near.original["units"]["pmra"] == "mas.yr**-1"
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
        query = req.url.params["QUERY"]
        assert "0.011" in query or "g.source_id IN (" in query
        return esa_response(req)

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


def test_esa_join_must_match_the_cone_ids():
    def handle(req):
        if "CONTAINS" in req.url.params["QUERY"]:
            return esa_response(req)
        return httpx.Response(200, content=DATA.replace(b"9007199254740993", b"1"))

    async def run():
        async with provider(handle) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert result.outcome.status == "partial"
    assert "did not match the cone page IDs" in result.outcome.detail
    assert not result.items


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
        if mode == "overflow" and "CONTAINS" in req.url.params["QUERY"]:
            data = data.replace(b'value="OK"', b'value="OVERFLOW"')
        if mode == "unit":
            data = data.replace(b'unit="deg"', b'unit="rad"')
        if mode == "truncated":
            return httpx.Response(200, content=data[:-30])
        if mode == "empty":
            root = ET.fromstring(data)
            root.find(".//TABLEDATA").clear()
            data = ET.tostring(root)
        return esa_response(req, data)

    async def run():
        async with provider(handle, limit=1 if mode == "limit" else 50) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert result.outcome.status == expected
    assert len(calls) == (
        4
        if mode == "overflow"
        else 2
        if mode in ("network", "http", "limit", "unit")
        else 1
    )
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
        return httpx.Response(
            200, content=data, headers={"Content-Type": "application/x-votable+xml"}
        )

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


def test_keyset_pages_deduplicate_and_keep_page_provenance():
    from copy import deepcopy

    pages = iter([[1, 2, 3, 4], [3, 4, 5, 6], [6, 7]])
    queries = []
    ids = []

    def handle(req):
        query = req.url.params["QUERY"]
        if "CONTAINS" in query:
            queries.append(query)
            ids[:] = next(pages)
        root = ET.fromstring(DATA)
        body = root.find(".//TABLEDATA")
        template = body[0]
        body.clear()
        for sid in ids:
            row = deepcopy(template)
            row[0].text = str(sid)
            body.append(row)
        return esa_response(req, ET.tostring(root))

    async def run():
        async with provider(handle, page_size=3, limit=8) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert [i.original["source_id"] for i in result.items] == list(
        map(str, range(1, 8))
    )
    assert result.returned_count == 7 and result.query_complete
    assert (
        result.pagination_supported
        and not result.truncated
        and result.total_count is None
    )
    assert "g.source_id > 3" in queries[1] and "g.source_id > 5" in queries[2]
    assert len({i.provenance[0].response_sha256 for i in result.items}) == 3


@pytest.mark.parametrize("media", ["text/html", "application/xml"])
def test_html_is_endpoint_specific_failure(media):
    async def run():
        async with provider(
            lambda req: httpx.Response(
                200,
                headers={"Content-Type": media},
                content=b"<html>maintenance</html>",
            )
        ) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert not result.query_complete and result.outcome.status == "unavailable"
    assert not result.items
    assert (
        result.endpoint in result.outcome.detail
        and "html" in result.outcome.detail.lower()
    )


def test_fallback_keeps_primary_diagnostic():
    from ep_mcp.adapters.gaia import AIP, AIP_UNITS, ESA

    def handle(req):
        if str(req.url).startswith(ESA):
            return httpx.Response(
                200, headers={"Content-Type": "text/html"}, content=b"<html/>"
            )
        fields = "".join(
            f'<FIELD name="{key}" unit="{unit}"/>' for key, unit in AIP_UNITS.items()
        )
        return httpx.Response(
            200,
            content=f'<VOTABLE><RESOURCE type="results"><INFO name="QUERY_STATUS" value="OK"/><TABLE>{fields}<DATA><TABLEDATA/></DATA></TABLE></RESOURCE></VOTABLE>',
        )

    async def run():
        async with provider(handle, fallback_to_aip=True) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert (
        result.query_complete and result.returned_count == 0 and result.endpoint == AIP
    )
    assert ESA in result.warnings[0]


@pytest.mark.parametrize("status", [429, 503, 200])
def test_failed_continuation_retains_first_page(status):
    attempts = []

    def reply(req):
        attempts.append(req)
        if len(attempts) <= 2:
            return esa_response(req)
        if status == 200:
            return httpx.Response(
                200, headers={"Content-Type": "text/html"}, content=b"<html/>"
            )
        return httpx.Response(status)

    async def run():
        async with provider(reply, page_size=2, limit=4) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert len(attempts) == (3 if status == 200 else 4)
    assert result.returned_count == 2 and result.truncated and not result.query_complete
    assert result.outcome.status == "partial"
    if status == 200:
        assert "text/html" in result.outcome.detail
    else:
        assert str(status) in result.outcome.detail and result.outcome.retryable


def test_cone_deadline_retains_verified_rows():
    calls = 0

    async def reply(req):
        nonlocal calls
        calls += 1
        if calls > 2:
            await asyncio.sleep(2)
        return esa_response(req)

    async def run():
        async with provider(reply, page_size=2, limit=4, cone_timeout=0.1) as gaia:
            return await gaia.cone_search(REGION)

    result = asyncio.run(run())
    assert calls == 3
    assert result.returned_count == 2 and result.truncated
    assert result.outcome.status == "partial" and result.outcome.retryable
    assert "deadline" in result.outcome.detail


def test_opt_in_aip_motion_covariance_projection():
    from ep_mcp.adapters.gaia import AIP_MOTION_UNITS

    values = dict(
        source_id="123",
        ra="10",
        dec="0",
        ref_epoch="2016",
        pmra_error="1.3",
        pmdec_error="2.1",
        ra_pmra_corr=".3",
        pmra_pmdec_corr="-.2",
    )

    def handle(request):
        fields, cells = [], []
        for key, unit in AIP_MOTION_UNITS.items():
            assert key in request.url.params["QUERY"]
            fields.append(f'<FIELD name="{key}" unit="{unit}"/>')
            cells.append(f"<TD>{values.get(key, '')}</TD>")
        return httpx.Response(
            200,
            content='<VOTABLE><RESOURCE type="results"><INFO name="QUERY_STATUS" value="OK"/><TABLE>'
            + "".join(fields)
            + "<DATA><TABLEDATA><TR>"
            + "".join(cells)
            + "</TR></TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>",
            headers={"Content-Type": "application/x-votable+xml"},
        )

    async def run():
        async with provider(handle, archive="aip", aip_motion_covariance=True) as gaia:
            return await gaia.cone_search(REGION)

    (row,) = asyncio.run(run()).items
    assert row.original["pmra_error"] == 1.3
    assert row.original["units"]["pmra_error"] == "mas.yr**-1"
    assert row.original["pmra_pmdec_corr"] == -0.2


@pytest.mark.parametrize("overflow", [False, True])
def test_screening_count_and_matching_share_selection(overflow):
    filters = []

    def handle(request):
        adql = request.url.params["QUERY"]
        filters.append(adql.split(" WHERE ", 1)[1].split(" ORDER BY ", 1)[0])
        if "COUNT(*)" in adql:
            units, values = {"source_count": ""}, {"source_count": "25"}
        else:
            units = SCREENING_UNITS
            values = {"source_id": "123", "ra": "10", "dec": "0", "ref_epoch": "2016",
                      "phot_g_mean_mag": "18"}
        fields = "".join(f'<FIELD name="{key}" unit="{unit}"/>' for key, unit in units.items())
        cells = "".join(f"<TD>{values.get(key, '')}</TD>" for key in units)
        tail = (
            '<INFO name="QUERY_STATUS" value="OVERFLOW"/>'
            if overflow and "COUNT(*)" in adql else ""
        )
        return httpx.Response(200, content=(
            '<VOTABLE><RESOURCE type="results"><INFO name="QUERY_STATUS" value="OK"/><TABLE>'
            f"{fields}<DATA><TABLEDATA><TR>{cells}</TR></TABLEDATA></DATA></TABLE>"
            f"{tail}</RESOURCE></VOTABLE>"
        ))

    async def run():
        async with provider(handle, archive="aip") as gaia:
            return await gaia.screening_sources(REGION), await gaia.screening_count(REGION)

    sources, count = asyncio.run(run())
    assert filters[0] == filters[1] and "phot_g_mean_mag <= 20" in filters[0]
    assert sources.query_complete and len(sources.items) == 1
    assert count.query_complete is not overflow
    if overflow:
        assert count.truncated and not count.items
    else:
        assert count.items[0].count == 25


@pytest.mark.parametrize("status", [303, 503])
def test_screening_async_job_submits_once_and_reads_esa_result(status):
    requests = []
    job = "/tap-server/tap/async/job-1"

    def handle(request):
        requests.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(status, headers={"Location": f"https://gea.esac.esa.int{job}"})
        if request.url.path.endswith("/phase"):
            return httpx.Response(200, text="COMPLETED")
        return httpx.Response(200, content=(
            '<VOTABLE><RESOURCE type="results"><INFO name="QUERY_STATUS" value="OK"/>'
            '<TABLE><FIELD name="source_count"/><DATA><TABLEDATA><TR><TD>9</TD></TR>'
            '</TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>'
        ))

    async def run():
        async with provider(handle, screening_async=True) as gaia:
            return await gaia.screening_count(REGION)

    count = asyncio.run(run())
    assert requests[0] == ("POST", "/tap-server/tap/async")
    if status == 503:
        assert len(requests) == 1 and not count.query_complete
    else:
        assert requests[1:] == [("GET", job + "/phase"), ("GET", job + "/results/result")]
        assert count.query_complete and count.items[0].count == 9
