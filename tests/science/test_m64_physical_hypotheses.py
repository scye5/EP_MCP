"""Offline reproduction and numerical checks against public reference measurements."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = ROOT / "benchmarks/physical_hypotheses"


@pytest.fixture(scope="module")
def evaluation(tmp_path_factory):
    output = tmp_path_factory.mktemp("m64") / "results.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "benchmarks.physical_hypotheses.evaluate",
            "--output",
            str(output),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    actual = json.loads(output.read_text())
    expected = json.loads((BENCHMARK / "results.json").read_text())
    for case in expected["cases"]:
        physics = case.get("conditional_physics")
        if not physics:
            continue
        flat_model = physics["independent_calculation"].get("flat_matter_lambda_check")
        if flat_model is not None:
            # The independent quadrature can differ in its last digits by runtime.
            for field in ("distance_pc", "lx_erg_s"):
                flat_model[field] = pytest.approx(flat_model[field], rel=1e-12, abs=0)
    assert actual == expected
    return actual


@pytest.fixture(scope="module")
def cases(evaluation):
    return {row["case"]["id"]: row for row in evaluation["cases"]}


@pytest.mark.parametrize(
    "identifier,distance",
    [("trappist-ordinary", 12.45412640), ("proxima-quiescent", 1.30191135)],
)
def test_stellar_luminosity_and_independent_error_endpoints(
    cases, identifier, distance
):
    case = cases[identifier]
    assert case["prediction"] == "known_stellar_xray_source"
    assert not any(h["luminosities"] for h in case["baseline_hypotheses"])
    conditional = case["conditional_physics"]
    assert case["observed_flux_metadata"]["flux_absorption"]["status"] == "unknown"
    assert conditional["absorption"]["status"] == "inferred"
    (stellar,) = conditional["hypotheses"]
    (estimate,) = stellar["luminosities"]
    reference = conditional["independent_calculation"]
    assert estimate["distance_pc"] == distance
    gaia = reference["gaia_distance_pc"]
    assert estimate["distance_bounds_pc"] == [gaia["p16"], gaia["p84"]]
    assert estimate["value_erg_s"] == pytest.approx(
        reference["independent_lx_erg_s"], rel=1e-12
    )
    for actual, expected in (
        ("distance_bounds_erg_s", "distance_only_lx_erg_s"),
        ("flux_bounds_erg_s", "flux_only_lx_erg_s"),
        ("endpoint_bounds_erg_s", "joint_endpoints_lx_erg_s"),
    ):
        assert estimate[actual] == pytest.approx(reference[expected], rel=1e-12)
    assert (
        estimate["endpoint_bounds_erg_s"][0]
        < estimate["value_erg_s"]
        < estimate["endpoint_bounds_erg_s"][1]
    )
    assert not stellar["excess_fluence_erg_cm2"]


def test_trappist_band_model_and_bolometric_ratio(cases):
    experiment = cases["trappist-ordinary"]["conditional_physics"]
    independent = experiment["independent_calculation"]
    published = independent["published_distance_check"]
    assert published["derived_at_published_pc"] == pytest.approx(
        published["published_lx_erg_s"], rel=0.002
    )
    assert published["gaia_over_published_distance_lx"] == pytest.approx(
        (12.45412640 / 12.1) ** 2
    )
    assert independent["literature_flux_comparison"][
        "current_over_comparison"
    ] == pytest.approx(2.16 / 4.49)
    (stellar,) = experiment["hypotheses"]
    ratio = stellar["lx_over_lbol"]
    assert ratio == pytest.approx(
        independent["conditional_lx_over_lbol"], rel=1e-12, abs=0
    )
    lo, hi = independent["lx_over_lbol_endpoints"]
    assert lo < ratio < hi


def test_named_agn_luminosity_and_host_event_separation(cases):
    bright = cases["ngc1566-bright"]
    low = cases["ngc1566-low"]
    assert {row["prediction"] for row in (bright, low)} == {"agn_candidate"}
    assert {row["binary_predictions"]["enhanced"] for row in (bright, low)} == {None}
    assert bright["association"]["groups"][0][
        "catalogue_pair_separation_arcsec"
    ] == pytest.approx(0.04738, abs=1e-5)
    for case in (bright, low):
        assert (
            case["observed_flux_metadata"]["flux_energy_band_kev"]["status"]
            == "inferred"
        )
        experiment = case["conditional_physics"]
        (agn,) = experiment["hypotheses"]
        (luminosity,) = agn["luminosities"]
        independent = experiment["independent_calculation"]["flat_matter_lambda_check"]
        assert luminosity["value_erg_s"] == pytest.approx(
            independent["lx_erg_s"], rel=2e-5
        )
        assert luminosity["rest_frame_value_erg_s"] is None
        assert agn["host_agn_status"] == "catalogued_agn"
        assert agn["transient_agn_assessment"] == "insufficient_evidence"
    reference = bright["conditional_physics"]["independent_calculation"]
    assert reference["literature_flux_comparison"][
        "current_over_comparison"
    ] == pytest.approx(5.83e-11 / 2.3e-12)


def test_historical_rows_kept_without_incompatible_ratio(cases):
    for identifier in ("ngc1566-bright", "proxima-quiescent"):
        (history,) = cases[identifier]["baseline_historical_assessments"]
        assert history["status"] == "not_comparable" and history["factor"] is None
        assert history["historical"]["measurement"]["value"] > 0
        assert history["historical"]["epoch"]["scale"] is None
        assert any("absorption" in reason for reason in history["reasons"])


def test_observed_ambiguous_fields_and_absent_aliases(cases):
    for identifier in ("stellar-ambiguous", "ep241101a-ambiguous"):
        case = cases[identifier]
        assert case["prediction"] == "unresolved"
        assert len(case["association"]["groups"]) > 1
        assert set(case["binary_predictions"].values()) == {None}
        assert any(h["name"] == "other_origin" for h in case["baseline_hypotheses"])
    assert cases["ep241109a"]["association"]["reference_alias_groups"] == 1
    assert cases["ep260729a"]["association"]["reference_alias_groups"] == 0
    assert any(
        p["status"] in {"partial", "unavailable"}
        for p in cases["ep260729a"]["association"]["providers"]
    )
    (liner,) = [
        h
        for h in cases["ngc404-candidate"]["baseline_hypotheses"]
        if h["name"] == "agn_activity"
    ]
    assert liner["host_agn_status"] == "not_established"
    assert liner["transient_agn_assessment"] == "insufficient_evidence"


def test_abstentions_and_unavailable_wxt_timing(evaluation):
    metrics = evaluation["metrics"]
    assert metrics["agn_host"]["precision"] == 1
    assert metrics["agn_host"]["recall_at_labelled_cases"] == pytest.approx(2 / 3)
    assert metrics["flare"]["precision"] is None
    assert metrics["flare"]["recall_at_labelled_cases"] == 0
    assert (
        metrics["flare"]["confusion_truth_rows_prediction_columns"]["positive"][
            "abstained"
        ]
        == 3
    )
    assert metrics["enhanced"]["unresolved_frequency_at_labelled_cases"] == 1
    assert all(axis["calibration"] is None for axis in metrics.values())
    outcomes = evaluation["outcome_confusion_truth_rows_prediction_columns"]
    assert outcomes["other_astrophysical_source"]["unresolved"] == 1
    assert evaluation["unresolved_outcome_frequency"] == pytest.approx(8 / 12)
    assert evaluation["wxt_numerical_temporal_validation"] == "not_available"
