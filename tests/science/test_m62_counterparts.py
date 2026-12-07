"""Check frozen observed replays separately from constructed astrometric controls."""

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from ep_mcp.models.archive import EquatorialPosition
from benchmarks.compare import json_close
from ep_mcp.services.coordinates import propagate_transverse_motion, separation_arcsec

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def benchmark():
    run = subprocess.run(
        [sys.executable, "-m", "benchmarks.counterparts.evaluate"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    expected = json.loads((ROOT / "benchmarks/counterparts/results.json").read_text())
    actual = json.loads(run.stdout)
    ok, difference = json_close(actual, expected)
    assert ok, f"replay output differs from the frozen result at {difference}"
    return actual


@pytest.fixture
def cases(benchmark):
    return {case["case_id"]: case for case in benchmark["cases"]}


def test_published_confirmed_sources_and_catalogued_components(cases):
    for case_id in ("ep260729a", "ep241109a", "3c273", "m33-nucleus"):
        case = cases[case_id]
        assert case["found_truth"] is True
        assert case["association_status"] == "incomplete_search"
    quasar = cases["3c273"]
    assert quasar["reference_matches"][0]["returned_group_positions"] == [1]
    assert {m["provider"] for m in quasar["alternatives"][0]["measurements"]} == {
        "SIMBAD",
        "NED",
    }
    assert any(
        any(m["name"] == "[LNH84] 3C 273 A" for m in alternative["measurements"])
        for alternative in quasar["alternatives"][1:]
    )


def test_constructed_crowd_and_three_catalogue_aliases(cases):
    crowd = cases["constructed-crowd"]
    assert crowd["highest_truth_rank"] == crowd["lowest_truth_rank"] == 2
    assert crowd["labelled_tp"] == 1 and crowd["labelled_fp"] == 2
    assert len(crowd["alternatives"]) == 3
    target = crowd["alternatives"][1]
    assert {m["provider"] for m in target["measurements"]} == {"SIMBAD", "NED", "Gaia"}
    variance = 210**2 / (2 * math.log(10))
    expected_density = math.exp(-(15**2) / (2 * variance)) / (2 * math.pi * variance)
    assert target["log_density"] == pytest.approx(math.log(expected_density))
    assert target["likelihood_ratio"] == pytest.approx(expected_density / 0.001)


def test_ambiguity_negatives_and_partial_provider_statuses(benchmark, cases):
    tie = cases["constructed-tie"]
    assert tie["association_status"] == "ambiguous"
    assert len(tie["alternatives"]) == 2
    assert tie["alternatives"][0]["log_density"] == pytest.approx(
        tie["alternatives"][1]["log_density"]
    )
    assert all(m["returned_group_positions"] for m in tie["reference_matches"])
    assert cases["ep241101a"]["found_truth"] is None
    assert cases["ep260812a"]["found_truth"] is None
    empty = cases["constructed-empty"]
    assert empty["association_status"] == "empty_cones" and not empty["alternatives"]
    interloper = cases["constructed-interloper"]
    assert interloper["labelled_fp"] == 1 and interloper["state"] == "negative"
    loss = cases["constructed-provider-loss"]
    assert loss["found_truth"] and loss["association_status"] == "incomplete_search"
    assert [p["status"] for p in loss["providers"]] == [
        "partial",
        "unavailable",
        "empty",
    ]
    assert loss["providers"][1]["warnings"]
    synthetic = benchmark["synthetic_controls_summary"]
    assert synthetic["false_unique_association_rate"]["denominator"] == 0
    assert synthetic["labelled_pair_precision"]["value"] == pytest.approx(2 / 5)
    assert synthetic["retrieval_recall"]["value"] == 1
    assert synthetic["labelled_pair_f1"]["value"] == pytest.approx(4 / 7)


def test_wxt_and_fxt_radii_remain_scoped(cases):
    wxt = cases["ep260729a"]["localization"]
    assert wxt["reported_radius_arcsec"]["value"] == 180
    assert wxt["search_radius_arcsec"] / 60 == 3.5
    assert wxt["analysis_confidence"]["status"] == "inferred"
    fxt = cases["ep241109a"]["localization"]
    assert fxt["search_radius_arcsec"] == fxt["reported_radius_arcsec"]["value"] == 15
    assert fxt["analysis_confidence"]["status"] == "confirmed"


def test_independent_astrometric_arithmetic(benchmark, cases):
    # These are numerical regression tolerances, not scientific acceptance limits.
    for case in cases.values():
        audit = case["astrometry"]
        if audit["separation_comparisons"]:
            assert audit["max_separation_residual_arcsec"] < 1e-8
        if case["origin"] == "observed":
            assert audit["fk5_icrs_residual_arcsec"] < 1e-7

    published = benchmark["published_gaia_audit"]
    dt = published["target_tcb_jyear"] - published["reference_tcb_jyear"]
    assert published["source_id"] == "2534635509050352256"
    assert published["native_to_epoch_shift_arcsec"] == pytest.approx(
        math.hypot(68.070, -9.713) * dt / 1000, abs=1e-8
    )
    assert published["cartesian_model_residual_arcsec"] < 1e-8
    assert published["max_covariance_residual_arcsec2"] < 1e-18
    assert published["simbad_j2000_projection_residual_arcsec"] < 1e-6


def test_high_declination_wrap_and_eastward_motion():
    first = EquatorialPosition(ra_deg=359.999, dec_deg=89.9, frame="ICRS")
    second = EquatorialPosition(ra_deg=0.001, dec_deg=89.9, frame="ICRS")
    half_chord = math.cos(math.radians(89.9)) * math.sin(math.radians(0.001))
    assert separation_arcsec(first, second) == pytest.approx(
        math.degrees(2 * math.asin(half_chord)) * 3600
    )
    moved = propagate_transverse_motion(first, 3000, 0, 10)
    assert moved.ra_deg < 90
    assert separation_arcsec(first, moved) == pytest.approx(
        math.degrees(math.atan(math.radians(30 / 3600))) * 3600
    )
