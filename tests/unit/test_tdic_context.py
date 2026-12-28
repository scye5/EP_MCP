"""Synthetic mapping boundaries. No synthetic responses enter scientific acceptance."""

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from ep_mcp.adapters.live_ep import LiveEPError
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.tdic import NoMatchHistory, WXTObservations
from ep_mcp.services.tdic_context import audit_flux, collect_context
from test_tdic_archive import provider


def test_flux_definitions_stay_on_the_reporting_row():
    raw = dict(
        obs_id="00000000001",
        flux=0,
        flux_err=0,
        energy_bands=[1, 2],
        flux_err_confidence=0.9,
        flux_band=[1, 3],
        flux_err_definition="interval",
    )
    a = audit_flux("detail", 0, "one", raw)
    b = audit_flux(
        "cone", 1, "two", dict(obs_id="00000000002", flux=0, energy_bands=[1, 2])
    )
    assert a.flux_err == 0 and a.error_confidence == 0.9 and a.flux_band == [1, 3]
    assert b.flux == 0 and b.flux_err is None
    assert b.flux_band is b.error_confidence is b.error_definition is None


def test_history_selectors():
    for params in [dict(source_id=1, ra=2), dict(ra=1, dec=0, radius_arcsec=301), {}]:
        with pytest.raises(ValidationError):
            WXTObservations(**params)
    for end in ["2024-01-01T00:00:00Z", "2024-01-02T00:00:01Z", "2024-01-01T12:00:00"]:
        with pytest.raises(ValidationError):
            NoMatchHistory(start_time="2024-01-01T00:00:00Z", end_time=end)


def test_pointing_and_pipeline():
    def handle(req):
        item = dict(obs_id="00000000001", record_id=4, exposure_time=0, url="omitted")
        if req.url.path.endswith("pipeline_no_match_history"):
            assert req.url.params["start_time"] == "2024-01-01T00:00:00+00:00"
            data = dict(
                observations=[dict(item, so_id=2, current_type="source")], count=1
            )
        else:
            assert req.url.params["levels"] == "2"
            if req.url.path.endswith("by_position"):
                assert req.url.params["radius_arcsec"] == "10.0"
            else:
                assert req.url.path.endswith("source/9/wxt_observations")
            data = dict(
                items=[item],
                total=3,
                count=1,
                source_id=9,
                bulk_download_items=["omitted"],
            )
        return {"status": "success", "data": data}

    async def run():
        pipeline = NoMatchHistory(
            start_time="2024-01-01T08:00:00+08:00", end_time="2024-01-01T01:00:00Z"
        )
        async with provider(handle, "TA_TOOLS") as p:
            result = await read_processed(p, pipeline)
            assert result.native["data"][0]["current_type"] == "source"
            assert "omitted" not in result.model_dump_json()
        async with provider(handle, "WXT_ACCESS") as p:
            with pytest.raises(LiveEPError):
                await read_processed(p, pipeline)
            for q in (
                WXTObservations(source_id=9),
                WXTObservations(ra=0, dec=0, radius_arcsec=10),
            ):
                r = await read_processed(p, q)
                assert (
                    r.native["truncated"] and r.native["data"][0]["exposure_time"] == 0
                )
                assert "omitted" not in r.model_dump_json()

    asyncio.run(run())


def test_missing_identity_does_not_query_arbitrary_source():
    obs = SimpleNamespace(
        identity=SimpleNamespace(so_id=None, id=None),
        localization=None,
        timing=SimpleNamespace(obs_time=None),
    )
    result = asyncio.run(collect_context(obs, None, None))
    assert result.summary.gaps == {"identity": "missing_so_id"}


def test_paired_missing_pointing_does_not_erase_observation():
    from ep_mcp.models.ep_observations import FXTObservationRecord

    row = FXTObservationRecord(obs_id="00000000001", pnt_ra=-999, pnt_dec=-999)
    assert row.invalid_pointing_pair == [-999, -999]
    assert row.pnt_ra is None and row.pnt_dec is None
    with pytest.raises(ValidationError):
        FXTObservationRecord(obs_id="00000000001", pnt_ra=-999, pnt_dec=0)


def test_id_link_is_independent_of_cone_membership():
    from ep_mcp.models.archive import EquatorialPosition

    position = EquatorialPosition(ra_deg=0, dec_deg=-35, frame="FK5_J2000")
    row = dict(obs_id="00000000001", source_id=3, ra=0, dec=35)
    far = audit_flux("fxt_source", 0, "id", row, position)
    assert far.within_search_radius is False
    assert far.separation_arcsec == pytest.approx(70 * 3600)
    near = audit_flux("fxt_source", 1, "id", dict(row, ra=359.999, dec=-35), position)
    assert near.within_search_radius and near.source_id == far.source_id


def test_first_observation_query_survives_snapshot_roundtrip():
    from pydantic import TypeAdapter
    from ep_mcp.models.tdic import FirstObservation, MeasuredFXT, ProcessedQuery

    adapter = TypeAdapter(ProcessedQuery)
    for q in (
        FirstObservation(source_id=8),
        WXTObservations(source_id=8),
        MeasuredFXT(source_id=8),
    ):
        assert adapter.validate_json(adapter.dump_json(q)) == q
