"""HiLIGT provider contract replay and independence of historical measurements."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.providers import XRayArchiveProvider
from ep_mcp.adapters.xray_surveys import RosatProvider
from ep_mcp.adapters.mission_tables import ErositaCatalogueProvider
from ep_mcp.models.archive import EquatorialPosition, TimeWindow
from ep_mcp.services.history import group_history

FIX = Path(__file__).parents[2] / "xray_archive/fixtures"
ERASS = Path(__file__).parents[1] / "fixtures/hiligt/erass1-cen-a.json"
ROS = json.loads((FIX / "response.json").read_bytes())[0]
UPPER = json.loads((FIX / "limit.json").read_bytes())[0]


def replay(
    data,
    *,
    mission="RosatSurvey",
    ra=187.2779,
    dec=2.0524,
    window=None,
    adapter=HiligtProvider,
    **options,
):
    requests = []

    def handle(req):
        requests.append(req)
        if isinstance(data, Exception):
            raise data
        return httpx.Response(
            200, content=data if isinstance(data, bytes) else json.dumps(data)
        )

    async def run():
        kwargs = dict(
            transport=httpx.MockTransport(handle),
            policy=HttpPolicy(retries=0),
            **options,
        )
        if adapter is HiligtProvider:
            kwargs["archive_mission"] = mission
        async with adapter(**kwargs) as client:
            common: XRayArchiveProvider = client
            assert "query_history" in common.capabilities().operations
            return await common.query_history(
                EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="ICRS"), window
            )

    return asyncio.run(run()), requests


def test_rosat_replay_and_params():
    result, req = replay([ROS, ROS])
    assert req[0].method == "GET" and req[0].url.path == "/ULSnewservice_passthru"
    assert req[0].url.params["FORMAT"] == "JSON" and req[0].url.params["nh"] == "3.0E20"
    assert result.outcome.status == "ok"
    rate, flux = result.items
    assert rate.kind == flux.kind == "detection" and rate.measurement.value == 7.8635
    assert flux.measurement.error_plus == ROS["_crate_flux_err"]
    assert flux.observation_id == "931734" and flux.instrument == "ROSAT-PSPC"
    assert (
        flux.epoch.value == ROS["_start_date"]
        and flux.end_epoch.value == ROS["_end_date"]
    )
    assert flux.confidence_convention is None and flux.epoch.scale is None
    assert flux.band.low_kev == 0.2 and flux.band.high_kev == 2
    assert flux.spectral_model == "power law, slope 1.7" and "3e+20" in flux.absorption
    assert flux.provenance[0].response_sha256 == result.evidence[0].response_sha256


def test_incomplete_erosita_json_is_unavailable():
    result, _ = replay(b"[\n", mission="eROSITA")
    assert result.outcome.status == "unavailable" and result.outcome.retryable
    assert result.outcome.detail == "Incomplete HiLIGT JSON observation array."
    assert not result.items and result.evidence[0].response_sha256


def test_incomplete_erosita_array_retries_identical_query():
    responses = iter([b"[\n", ERASS.read_bytes()])
    requests = []

    def handle(request):
        requests.append(request.url)
        return httpx.Response(200, content=next(responses))

    async def run():
        async with HiligtProvider(
            "eROSITA", transport=httpx.MockTransport(handle),
            policy=HttpPolicy(retries=1, interval_seconds=0),
        ) as client:
            return await client.query_history(
                EquatorialPosition(ra_deg=201.365, dec_deg=-43.019, frame="ICRS")
            )

    result = asyncio.run(run())
    assert len(requests) == 2 and requests[0] == requests[1]
    assert result.outcome.status == "ok" and len(result.items) == 6
    assert result.outcome.query["incomplete_response_retries"] == 1
    assert len(result.evidence) == 2
    assert result.items[0].provenance[0].response_sha256 == result.evidence[0].response_sha256


def test_rosat_limit():
    result, _ = replay([UPPER], ra=15.234, dec=5.678)
    assert result.outcome.status == "nondetection"
    rate, flux = result.items
    assert (
        rate.measurement.value == float(UPPER["_ul"])
        and flux.measurement.value == UPPER["_ul_flux"]
    )
    assert flux.kind == "upper_limit" and flux.measurement.error_plus is None
    assert "3 sigma" in flux.confidence_convention and flux.confidence is None


def test_erass_placeholders_and_overlap():
    h, _ = replay(ERASS.read_bytes(), mission="eROSITA", ra=201.365, dec=-43.019)
    assert h.outcome.status == "ok" and len(h.items) == 6
    assert {i.kind for i in h.items} == {"detection"}
    assert {i.observation_id for i in h.items} == {"[200132]"}
    native, _ = replay(
        (ERASS.parents[1] / "mission_tables/DR1_Main.xml").read_bytes(),
        adapter=ErositaCatalogueProvider,
        ra=201.365,
        dec=-43.019,
    )
    groups = group_history([h, native, h])
    assert len(groups) == 1 and groups[0].basis == "overlapping_dataset"
    assert len(groups[0].measurements) == len(h.items) + len(native.items)
    assert len({(i.band.low_kev, i.band.high_kev) for i in groups[0].measurements}) == 4


def test_native_rosat_and_hiligt_share_one_survey_dataset():
    h, _ = replay([ROS])
    n, _ = replay((FIX / "ros.xml").read_bytes(), adapter=RosatProvider)
    (group,) = group_history([n, h])
    assert group.key == ("ROSAT", "RASS") and len(group.measurements) == 4
    assert {m.provenance[0].provider for m in group.measurements} == {"ROSAT", "HiLIGT"}


@pytest.mark.parametrize(
    "data,status",
    [
        (b"[]", "empty"),
        ((FIX / "empty.json").read_bytes(), "partial"),
        (b"[\n", "unavailable"),
        (b"<html/>", "unavailable"),
        (b'{"error":true}', "unavailable"),
        ([{"_status": "Failed"}], "unavailable"),
        ([ROS, {"_status": "Failed"}], "partial"),
        ([{**ROS, "_ul": 5}], "partial"),
        ([{**ROS, "_ra": 0}], "partial"),
        ([{**ROS, "_elow": None}], "partial"),
        (httpx.ReadTimeout("timeout"), "unavailable"),
    ],
)
def test_outcomes(data, status):
    result, _ = replay(data)
    assert result.outcome.status == status


def test_zero_rate_and_positive_upper_bound_are_distinct():
    detection, _ = replay([{**ROS, "_crate": 0, "_crate_flux": 0}])
    assert (
        detection.items[0].kind == "detection"
        and detection.items[0].measurement.value == 0
    )
    limit, _ = replay([{**UPPER, "_crate": 0}], ra=15.234, dec=5.678)
    assert limit.outcome.status == "nondetection"


def test_options_and_time_window():
    with pytest.raises(ValueError):
        HiligtProvider("unknown")
    with pytest.raises(ValueError):
        HiligtProvider(sigma=0)
    result, req = replay([], blackbody_ev=100, use_catalogue=False)
    assert (
        req[0].url.params["specparam"] == "0.1" and req[0].url.params["usecat"] == "no"
    )
    window = TimeWindow(start="2025-01-01T00:00:00Z", end="2025-02-01T00:00:00Z")
    result, req = replay([], window=window)
    assert result.outcome.status == "unsupported" and not req


def test_different_candidate_positions_cannot_be_grouped():
    h, _ = replay([ROS])
    other, _ = replay([UPPER], ra=15.234, dec=5.678)
    with pytest.raises(ValueError, match="same target"):
        group_history([h, other])


def test_pointed_rosat_grouping_and_separate_observation_ids():
    from ep_mcp.adapters.xray_surveys import RosatPointedProvider

    observed = {**ROS, "_mission": "ROSAT-pointed-PSPC"}
    h, _ = replay(
        [observed, {**observed, "_obsid": "different"}], mission="RosatPointedPSPC"
    )
    assert len(group_history([h])) == 2
    n, _ = replay(
        (ERASS.parents[1] / "mission_tables/pointed.xml").read_bytes(),
        adapter=RosatPointedProvider,
    )
    (group,) = group_history([h, n])
    assert group.basis == "overlapping_dataset" and group.key == (
        "ROSAT",
        "pointed",
        "PSPC",
    )
    assert {m.observation_id for m in group.measurements} == {
        "different",
        "931734",
        "CA141509P.N1",
    }


def test_no_data_marker_for_requested_target():
    result, _ = replay(
        (FIX / "empty.json").read_bytes(), mission="XMMpnt", ra=15.234, dec=5.678
    )
    assert result.outcome.status == "empty" and result.outcome.coverage == "unknown"


def test_missing_limit_significance_is_partial():
    result, _ = replay([{**UPPER, "_ulsig": None}], ra=15.234, dec=5.678)
    assert (
        result.outcome.status == "partial"
        and result.items[0].confidence_convention is None
    )
