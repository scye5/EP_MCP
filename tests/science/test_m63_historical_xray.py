"""Reproduce the historical pilot and check its independent native and paper references."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from astropy.io.votable import parse_single_table

from benchmarks.compare import json_close

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = ROOT / "benchmarks/historical_xray"


@pytest.fixture(scope="module")
def evaluation():
    result = subprocess.run(
        [sys.executable, "-m", "benchmarks.historical_xray.evaluate"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    actual = json.loads(result.stdout)
    expected = json.loads((BENCHMARK / "results.json").read_text())
    ok, difference = json_close(actual, expected)
    assert ok, f"replay output differs from the frozen result at {difference}"
    return actual


def test_catalogue_records_agree_with_separate_primary_extracts(evaluation):
    for c in evaluation["catalogue_checks"]:
        assert c["native_coordinates_deg"] == pytest.approx(
            c["published_coordinates_deg"], rel=0, abs=1e-9
        )
        assert c["measured_value"] == pytest.approx(
            c["published_value"], rel=1e-8, abs=0
        )
        assert c["normalized_exposure_s"] == pytest.approx(
            c["published_exposure_s"], rel=1e-8
        )
        assert c["provider_separation_arcsec"] == pytest.approx(
            c["independent_icrs_separation_arcsec"], abs=0.01
        )
        assert c["epoch"] is None
        if "published_error" in c:
            assert c["published_error"] == c["normalized_error"]
        if "published_observation_id" in c:
            assert c["published_observation_id"] == c["observation_id"]
    *_, central = evaluation["catalogue_checks"]
    assert central["mean_of_normalized_asymmetric_errors"] == pytest.approx(
        central["published_combined_error"], rel=1e-8, abs=0
    )


def test_independent_pointing_and_targeted_nondetection(evaluation):
    pointing = evaluation["coverage_checks"]["rosmaster"]
    entries = parse_single_table(str(ROOT / pointing["reference"])).to_table()
    row = next(r for r in entries if r["obs_id"] == pointing["observation_id"])
    assert float(row["t_exptime"]) == pointing["exposure_s"]
    assert float(row["t_min"]) == float(pointing["native_t_min"])
    assert float(row["t_max"]) == float(pointing["native_t_max"])
    assert pointing["coverage"] == "unknown"
    limited = evaluation["pleiades_limit"]
    entries = parse_single_table(str(ROOT / limited["reference"])).to_table()
    row = next(r for r in entries if r["name"] == limited["record_id"])
    assert row["limit_count_rate"] == limited["qualifier"] == "<"
    assert float(row["count_rate"]) == limited["value"] and limited["unit"] == "ct/s"
    assert limited["confidence"] is None and limited["band"] is None


def test_limits_and_scoped_coverage(evaluation):
    assert evaluation["coverage_checks"]["casa_mapped_coverage"] == "outside_release"
    for check in evaluation["eROSITA_limit_checks"]:
        assert check["mapped_value"] == check["native_value"]
        assert check["mapped_exposure_s"] == check["native_exposure_s"]
        assert check["coverage"] == "covered" and check["unit"] == "erg cm^-2 s^-1"
        assert check["band_kev"] == [0.2, 2.3] and check["confidence"] == 0.9987
    rass = evaluation["hiligt_limit_check"]
    assert rass["mapped_band"] == {"low_kev": 0.2, "high_kev": 2}
    assert [x["value"] for x in rass["observing_bounds"]] == rass["published_bounds"]
    assert all(x["scale"] is None for x in rass["observing_bounds"])
    assert rass["mapped_rate"]["value"] == rass["native_rate"]
    assert rass["mapped_flux"]["value"] == rass["native_flux"]
    assert rass["exposure_s"] == rass["native_exposure_s"]
    assert rass["mapped_confidence"] is None and rass["native_sigma"] == 3


def test_duplicate_handling_and_partial_archive_retention(evaluation):
    science = evaluation["cross_mission_and_deduplication"]
    assert science["after_exact_rosat_replay"] == science["retained_rosat_measurements"]
    assert science["nominal_rosat_groups"] > 1
    assert science["rosat_band_factor"] == pytest.approx(
        science["independent_quadrature_factor"]
    )
    for comparisons in science["real_archive_synthetic_wxt_guard"].values():
        assert comparisons and all(c["factor"] is None for c in comparisons)
    cases = {c["case"]: c for c in evaluation["cases"]}
    assert all(
        o["coverage"] == "unknown" and o["limits"] == 0
        for o in cases["erass-blank-position"]["operations"]
        if o["status"] == "empty"
    )
    cen = cases["cen-a"]
    hard = next(row for row in cen["operations"] if row["operation_key"] == "dr2_hard")
    assert hard["status"] == "partial" and hard["detections"] == 1
    assert hard["warnings"] and not hard["complete"]
    (group,) = cen["groups"]
    assert group["basis"] == "overlapping_dataset" and group["providers"] == [
        "HiLIGT",
        "eROSITA",
    ]
    assert group["measurements"] == sum(q["returned"] for q in cen["operations"])


def test_published_variability_and_insufficient_evidence_guards(evaluation):
    replay = {
        c["id"]: c for c in evaluation["literature_variability"][0]["comparisons"]
    }
    for result in replay.values():
        assert result["status"] == result["expected_status"]
        assert result["factor"] == pytest.approx(result["independent_factor"])
    lo, hi = replay["consistent"]["endpoint_interval"]
    assert lo < 1 < hi
    assert replay["large-rise"]["endpoint_interval"][0] > 1
    limit = replay["limit-constrained"]
    assert (
        limit["endpoint_interval"] is None
        and limit["native_limit_confidence"] == 0.9987
    )
    assert limit["lower_bound_at_later_lower_endpoint"] == pytest.approx(7 / 0.22)
    assert replay["no_coverage"]["status"] == "no_comparison"
