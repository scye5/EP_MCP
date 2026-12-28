"""Replay archived catalogue tables and synthetic native limit responses."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.mission_tables import ErositaCatalogueProvider
from ep_mcp.adapters.providers import XRayArchiveProvider
from ep_mcp.adapters.runtime import prefer_erosita_catalogue
from ep_mcp.adapters.xray_surveys import (
    ErositaLimitProvider,
    ErositaProvider,
    RosatProvider,
)
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    EquatorialPosition,
    TimeWindow,
    XRayMeasurement,
)

FIXTURES = Path(__file__).parents[2] / "xray_archive/fixtures"
POS = EquatorialPosition(ra_deg=194, dec_deg=-5.7, frame="ICRS")


def run(provider_type, content, *, status=200, window=None, **kwargs):
    requests = []

    def handle(request):
        requests.append(request)
        if isinstance(content, Exception):
            raise content
        return httpx.Response(status, content=content)

    async def query():
        async with provider_type(
            policy=HttpPolicy(retries=0),
            transport=httpx.MockTransport(handle),
            **kwargs,
        ) as client:
            common: XRayArchiveProvider = client
            assert "query_history" in common.capabilities().operations
            result = await common.query_history(POS, window)
            ArchiveQueryResult[XRayMeasurement].model_validate_json(
                result.model_dump_json()
            )
            return result

    return asyncio.run(query()), requests


def test_rosat_count_rate_and_optional_fit():
    data = (FIXTURES / "ros.xml").read_bytes()
    result, requests = run(RosatProvider, data)
    assert requests[0].url.path == "/viz-bin/votable"
    rate, flux = result.items
    assert result.outcome.status == "ok" and rate.measurement.unit == "ct/s"
    assert (rate.measurement.value, rate.measurement.error_plus) == (7.8635, 0.1474)
    assert (
        flux.measurement.value == 9.8390e-11
        and flux.absorption == "absorption corrected"
    )
    assert flux.position.original["frame"] == "FK5_J2000"
    assert flux.provenance[0].record_id == "2RXS J122906.6+020309"
    nullable, _ = run(RosatProvider, data.replace(b"9.8390e-11", b"NaN"))
    assert len(nullable.items) == 1 and nullable.outcome.status == "ok"


def test_rosat_cone_uses_requested_search_radius():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, content=(FIXTURES / "ros.xml").read_bytes())

    async def query():
        async with RosatProvider(
            transport=httpx.MockTransport(handle),
            policy=HttpPolicy(interval_seconds=0),
        ) as provider:
            assert provider.capabilities().operations == (
                "query_history",
                "cone_search",
            )
            region = Cone(center=POS, radius=0.5, unit="arcmin")
            result = await provider.cone_search(region)
            assert result.outcome.operation == "cone_search"
            assert result.outcome.query["region"] == region.model_dump(mode="json")
            assert result.outcome.status == "ok" and result.items
            invalid = await provider.cone_search(Cone(center=POS, radius=2, unit="deg"))
            assert invalid.outcome.status == "invalid_input"

    asyncio.run(query())
    (request,) = requests
    assert float(request.url.params["-c.rs"]) == pytest.approx(30)


def test_erass_flux_and_truncation():
    data = (FIXTURES / "eros.xml").read_bytes()
    result, _ = run(ErositaProvider, data, limit=1)
    (item,) = result.items
    assert result.truncated and result.outcome.status == "partial"
    assert item.measurement.value == 1.55737944e-13 and item.band.high_kev == 2.3
    assert item.measurement.error_minus > 0
    assert item.original["native_unit"] == "mW.m**-2"


def test_erosita_cone_falls_back_to_published_main_catalogue():
    requests = []

    def native(request):
        requests.append(request)
        raise httpx.ConnectError("synthetic connection failure")

    def vizier(request):
        requests.append(request)
        return httpx.Response(200, content=(FIXTURES / "eros.xml").read_bytes())

    async def check():
        async with (
            ErositaCatalogueProvider(
                transport=httpx.MockTransport(native), policy=HttpPolicy(retries=0)
            ) as primary,
            ErositaProvider(
                transport=httpx.MockTransport(vizier), policy=HttpPolicy(retries=0)
            ) as fallback,
        ):
            region = Cone(center=POS, radius=90, unit="arcsec")
            result = await prefer_erosita_catalogue(
                region, primary.cone_search, fallback.cone_search
            )
            assert result.outcome.operation == "cone_search"
            assert result.outcome.release == "DR1 eRASS1 main" and result.items
            assert "eRODat DR1_Main unavailable" in result.warnings[-1]
            assert (
                result.items[0].provenance[0].source_url.startswith("https://vizier.")
            )
            assert result.items[0].band.high_kev == 2.3

    asyncio.run(check())
    assert len(requests) == 2
    assert requests[1].url.params["-source"] == "J/A+A/682/A34/erass1-m"
    assert float(requests[1].url.params["-c.rs"]) == 90


@pytest.mark.parametrize(
    "payload,status,expected",
    [
        ((FIXTURES / "no_match.xml").read_bytes(), 200, "empty"),
        (b"<VOTABLE><INFO name='Error'/></VOTABLE>", 200, "unavailable"),
        (b"<VOTABLE>", 200, "partial"),
        (b"", 503, "unavailable"),
        (
            (FIXTURES / "eros.xml").read_bytes().replace(b"mW.m**-2", b"Jy"),
            200,
            "partial",
        ),
    ],
)
def test_catalogue_outcomes(payload, status, expected):
    result, _ = run(ErositaProvider, payload, status=status)
    assert result.outcome.status == expected and result.outcome.coverage == "unknown"
    assert not result.items


@pytest.mark.parametrize(
    "provider", [RosatProvider, ErositaProvider, ErositaLimitProvider]
)
def test_time_filter(provider):
    window = TimeWindow(start="2024-01-01T00:00:00Z", end="2025-01-01T00:00:00Z")
    result, requests = run(provider, b"", window=window)
    assert result.outcome.status == "unsupported" and not requests


LIMIT = dict(
    ra=194,
    dec=-5.7,
    band="024",
    dr_survey="DR1_eRASS1",
    de_sky=True,
    Exposure=124,
    UL_B=2.1e-13,
    UL_S=1.3e-13,
    Flag_pos=1,
)


def test_native_limit():
    result, requests = run(ErositaLimitProvider, json.dumps(LIMIT))
    assert requests[0].url.path == "/erodat/upperlimit/service"
    b, s = result.items
    assert result.outcome.status == "ok" and result.outcome.coverage == "covered"
    assert (
        b.kind == "upper_limit" and b.confidence == 0.9987 and b.exposure.value == 124
    )
    assert s.measurement.value == 1.3e-13 and "additional source" in s.statistic
    assert s.quality_flags == ("near detected source",)


def test_nonfinite_source_map_limit_preserves_finite_background_limit():
    result, _ = run(ErositaLimitProvider, json.dumps({**LIMIT, "UL_S": float("inf")}))
    (background,) = result.items
    assert (result.outcome.status, result.outcome.coverage) == ("partial", "covered")
    assert "UL_S" in result.warnings[0]
    assert background.measurement.value == LIMIT["UL_B"]
    assert background.original["UL_S"] == "Infinity"
    assert background.provenance[0].field_locator == "UL_B"


def test_nonfinite_dr1_limit_recovers_published_method_on_control_photometry():
    # The finite reference limit is from the Cen A DR1 control. Replace only
    # that field with Infinity to exercise recovery from the photometry.
    data = {
        **LIMIT,
        "UL_B": 1.019194928106315e-12,
        "UL_S": float("inf"),
        "Count": 125,
        "Bkg_counts": 2.2252907752990723,
        "Bkg_SourceMap": 139.78421020507812,
    }
    result, _ = run(ErositaLimitProvider, json.dumps(data))
    _, recovered = result.items
    assert recovered.measurement.value == pytest.approx(
        1.969419907103115e-13, rel=2e-6, abs=0
    )
    assert recovered.original["UL_S"] == "Infinity"
    assert (
        recovered.original["derived_UL_S"]["method_version"]
        == "erosita-dr1-source-map-limit-v1"
    )
    assert "derived from published aperture photometry" in recovered.quality_flags
    assert not result.query_complete and result.outcome.status == "partial"


@pytest.mark.parametrize(
    "changes,status,coverage",
    [
        ({"de_sky": False}, "empty", "outside_release"),
        ({"Exposure": 0}, "empty", "no_coverage"),
        ({"Exposure": None}, "partial", "unknown"),
        ({"band": "023"}, "partial", "unknown"),
        ({"Flag_pos": 2}, "partial", "unknown"),
        ({"error": "bad request"}, "unavailable", "unknown"),
    ],
)
def test_positional_limit_outcomes(changes, status, coverage):
    result, _ = run(ErositaLimitProvider, json.dumps({**LIMIT, **changes}))
    assert (result.outcome.status, result.outcome.coverage) == (status, coverage)
    assert not result.items


def test_native_footprint_error_is_not_a_service_outage():
    result, _ = run(ErositaLimitProvider, '{"error": "Position not in DE sky"}')
    assert (result.outcome.status, result.outcome.coverage) == (
        "empty",
        "outside_release",
    )
    assert not result.items and result.evidence


@pytest.mark.parametrize(
    "failure, phase",
    [(httpx.ConnectTimeout("timeout"), "connect"), (httpx.ReadError("read"), "read")],
)
def test_native_limit_transport_phase(failure, phase):
    result, _ = run(ErositaLimitProvider, failure)
    assert result.outcome.status == "unavailable"
    assert result.outcome.coverage == "unknown" and result.outcome.retryable
    assert f"phase={phase}" in result.outcome.detail
    assert not result.items


def test_native_malformed_json_is_retryable_unavailable():
    result, _ = run(ErositaLimitProvider, b"{")
    assert result.outcome.status == "unavailable" and result.outcome.retryable
    assert result.outcome.coverage == "unknown" and not result.items


def test_dr2_limit_band_contract():
    result, req = run(
        ErositaLimitProvider,
        json.dumps({**LIMIT, "dr_survey": "DR2_eRASSc3", "band": "023"}),
        release="DR2_eRASSc3",
        band="023",
    )
    assert req[0].url.params["dr_survey"] == "DR2_eRASSc3"
    assert all(
        i.band.low_kev == 2.3
        and i.band.high_kev == 5.0
        and i.kind == "upper_limit"
        and i.instrument == "eROSITA"
        for i in result.items
    )
    assert len(result.items) == 2 and result.outcome.release == "DR2_eRASSc3"


def test_pleiades_qualifier_controls_detection():
    from ep_mcp.adapters.mission_tables import RosatPleiadesProvider
    from xml.etree import ElementTree as ET

    # Hand-built inline data for the inspected HEASARC schema.
    root = ET.parse(
        Path(__file__).parents[1] / "fixtures/mission_tables/pleiades.xml"
    ).getroot()
    table = root.find(".//{*}TABLE")
    body = table.find("{*}DATA")
    body.clear()
    tr = ET.SubElement(ET.SubElement(body, "TABLEDATA"), "TR")
    for value in ("synthetic star", "194", "-5.7", "", "0", "3.5"):
        ET.SubElement(tr, "TD").text = value
    result, _ = run(RosatPleiadesProvider, ET.tostring(root))
    (star,) = result.items
    assert result.outcome.status == "ok" and star.kind == "detection"
    assert star.measurement.value == 0 and star.signal_to_noise == 3.5
    tr[3].text = "?"
    result, _ = run(RosatPleiadesProvider, ET.tostring(root))
    assert result.outcome.status == "partial" and not result.items


@pytest.mark.parametrize("signed_exponent", [-2.188, 0.25])
def test_synthetic_rosat_fitted_index(signed_exponent):
    data = (
        (FIXTURES / "ros.xml")
        .read_text()
        .replace(
            "<DATA><TABLEDATA>",
            '<FIELD name="Gammap" datatype="double"/><DATA><TABLEDATA>',
        )
        .replace("</TR>", f"<TD>{signed_exponent}</TD></TR>")
    )
    result, requests = run(RosatProvider, data.encode())
    rate, flux = result.items
    assert "Gammap" in requests[0].url.params["-out"].split(",")
    assert flux.photon_index == -signed_exponent and rate.photon_index is None
    assert flux.original["row"]["Gammap"] == str(signed_exponent)


def test_heasarc_2rxs_count_rate_preserves_measurement_scope():
    from ep_mcp.adapters.mission_tables import RosatHeasarcProvider

    raw = b"""<VOTABLE><RESOURCE><INFO name="QUERY_STATUS" value="OK"/>
    <TABLE><FIELD name="name"/><FIELD name="ra" unit="deg"/>
    <FIELD name="dec" unit="deg"/><FIELD name="count_rate" unit="ct/s"/>
    <FIELD name="count_rate_error" unit="ct/s"/><DATA><TABLEDATA>
    <TR><TD>2RXS test</TD><TD>194</TD><TD>-5.7</TD><TD>0.4</TD><TD>0.03</TD></TR>
    </TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>"""

    def handle(request):
        assert "FROM rass2rxs" in request.url.params["QUERY"]
        return httpx.Response(200, content=raw)

    async def query():
        async with RosatHeasarcProvider(
            transport=httpx.MockTransport(handle)
        ) as client:
            return await client.cone_search(Cone(center=POS, radius=210, unit="arcsec"))

    result = asyncio.run(query())
    assert result.outcome.status == "partial"
    assert len(result.items) == 1
    item = result.items[0]
    assert item.quantity == "count_rate" and item.measurement.error_plus == 0.03
    assert item.confidence is None


def test_vizier_database_error_is_retryable():
    raw = b'<VOTABLE><RESOURCE><INFO name="QUERY_STATUS" value="ERROR">Postgres connect error</INFO></RESOURCE></VOTABLE>'
    result, _ = run(RosatProvider, raw)
    assert result.outcome.status == "unavailable"
    assert result.outcome.retryable is True
    assert not result.items
