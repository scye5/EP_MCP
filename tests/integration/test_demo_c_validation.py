"""Subprocess tests for the Demo C validation scripts added on 2026-12-22."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
PERMUTATION_SCRIPT = ROOT / "examples/demo_c_permutation_control.py"
REPRODUCIBILITY_SCRIPT = ROOT / "examples/demo_c_reproducibility.py"
SENSITIVITY_SCRIPT = ROOT / "examples/demo_c_sensitivity.py"
CONTAINMENT_SCRIPT = ROOT / "examples/demo_c_containment_assumption.py"
FILLED_SCRIPT = ROOT / "examples/demo_c_filled_comparison.py"
PREREG_SCRIPT = ROOT / "examples/demo_c_preregistered_eval.py"
PACKAGE_SCRIPT = ROOT / "examples/demo_c_wxt_package.py"
SCREEN_SCRIPT = ROOT / "examples/screen_demo_c.py"

HEADER = [
    "type",
    "src_name",
    "id",
    "obs_id",
    "ra",
    "dec",
    "pos_err",
    "flux",
    "significance",
    "obs_time",
    "simbad_name",
    "category",
    "classification",
    "tags",
    "r_ra",
    "r_dec",
    "r_sep",
]
ROWS = [
    [
        "source", "ep001wxt1s1", "1", "OBS1", "58.837", "31.037", "2.57",
        "4.94e-11", "12.231", "2026-11-18 09:10:43", "X Per", "XRB",
        "HMXB", "['known_source']", "58.846", "31.046", "41.82",
    ],
    [
        "source", "ep002wxt1s1", "2", "OBS2", "7.126", "59.232", "2.855",
        "1.9e-11", "6.112", "2026-11-17 01:00:00", "V709 Cas", "CV",
        "CV", "['known_source']", "", "", "",
    ],
    [
        "source", "ep003wxt1s1", "3", "OBS3", "20.0", "10.0", "2.1",
        "2.0e-11", "7.0", "2026-11-18 03:00:00", "VX Ari", "Star",
        "RS CVn Variable", "['known_source', 'stellar_flare']", "20.01",
        "10.01", "30.0",
    ],
    [
        "source", "ep006wxt1s1", "6", "OBS6", "100.0", "10.0", "2.0",
        "2.5e-11", "9.0", "2026-11-18 04:00:00", "PKS 1000+10", "AGN",
        "Seyfert 1", "['known_source']", "100.01", "10.01", "50.0",
    ],
    [
        "source", "ep007wxt1s1", "7", "OBS7", "58.85", "31.05", "2.4",
        "3.0e-11", "8.0", "2026-11-19 02:00:00", "X Per", "XRB",
        "HMXB", "['known_source']", "58.87", "31.03", "94.8",
    ],
    [
        "source", "ep004wxt1s1", "4", "OBS4", "120.0", "-20.0", "3.0",
        "1.0e-11", "5.5", "2026-11-19 00:30:00", "", "Unverified",
        "Unverified", "[]", "", "", "",
    ],
    [
        "cosmic_ray", "ep005wxt1s1", "5", "OBS5", "0", "0", "0", "0", "0",
        "2026-11-19 00:30:00", "", "", "", "[]", "", "", "",
    ],
]
TRUTH_ROWS = [
    ["candidate_id", "source_key", "truth_type", "truth_basis"],
    ["ep001wxt1s1", "X Per", "XRB", "test fixture"],
    ["ep007wxt1s1", "X Per", "XRB", "test fixture"],
    ["ep002wxt1s1", "V709 Cas", "CV", "test fixture"],
    ["ep003wxt1s1", "VX Ari", "flare", "test fixture"],
    ["ep006wxt1s1", "PKS 1000+10", "AGN", "test fixture"],
]


def _write_csv(path: Path) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(ROWS)
    return path


def _write_truth(path: Path) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerows(TRUTH_ROWS)
    return path


def _run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_permutation_control_script(tmp_path):
    result = _run(
        PERMUTATION_SCRIPT,
        "--output-dir",
        str(tmp_path),
        "--label-permutations",
        "200",
        "--geometry-permutations",
        "12",
        "--seed",
        "7",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "permutation_report.json").read_text(encoding="utf-8"))
    assert report["demo"] == "demo-c-permutation-control"
    assert report["synthetic"] is True
    assert report["n_cases"] == 30
    assert report["observed_label_accuracy"] == 0.9333
    controls = {item["control"]: item for item in report["controls"]}
    assert set(controls) == {"label_permutation", "counterpart_permutation"}
    label = controls["label_permutation"]
    assert label["n_permutations"] == 200
    assert label["null_mean"] < 0.6
    assert label["n_ge_observed"] == 0
    assert label["empirical_p"] == round(1 / 201, 6)
    geometry = controls["counterpart_permutation"]
    assert geometry["n_permutations"] == 12
    assert geometry["null_mean"] < 0.9
    assert geometry["empirical_p"] == round(1 / 13, 6)
    assert (tmp_path / "permutation_report.md").is_file()


def test_reproducibility_script_is_deterministic(tmp_path):
    first_dir = tmp_path / "run1"
    second_dir = tmp_path / "run2"
    first = _run(REPRODUCIBILITY_SCRIPT, "--output-dir", str(first_dir))
    second = _run(REPRODUCIBILITY_SCRIPT, "--output-dir", str(second_dir))
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    first_text = (first_dir / "reproducibility_report.json").read_text(encoding="utf-8")
    second_text = (second_dir / "reproducibility_report.json").read_text(encoding="utf-8")
    assert first_text == second_text
    report = json.loads(first_text)
    assert report["demo"] == "demo-c-reproducibility"
    assert report["byte_identical"] is True
    assert report["run1_sha256"] == report["run2_sha256"]
    assert report["rules_version"] == "0.2"
    assert len(report["dataset_sha256"]) == 64
    assert report["bytes"] > 10_000


def test_sensitivity_script(tmp_path):
    result = _run(SENSITIVITY_SCRIPT, "--output-dir", str(tmp_path))
    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "sensitivity_report.json").read_text(encoding="utf-8"))
    assert report["demo"] == "demo-c-sensitivity"
    assert report["synthetic"] is True
    assert report["baseline"]["label_accuracy"] == 0.9333
    assert report["baseline"]["total"] == 30
    scenarios = report["scenarios"]
    assert len(scenarios) >= 50
    by_key = {(item["parameter"], item["value"]): item for item in scenarios}
    radius = by_key[("localization.radius_scale", 1.5)]
    assert radius["flipped_vs_baseline"] > 0
    assert radius["label_accuracy"] < 1.0
    assert all(
        case_id.startswith("EP-DEMO-") for case_id in radius["flipped_candidate_ids"]
    )
    assert by_key[("crossmatch.p_chance_max", 0.3)]["flipped_vs_baseline"] == 2
    assert any(item["flipped_vs_baseline"] > 0 for item in scenarios)
    assert (tmp_path / "sensitivity_report.md").is_file()


def test_containment_assumption_script(tmp_path):
    csv_path = _write_csv(tmp_path / "wxt_sample.csv")
    result = _run(
        CONTAINMENT_SCRIPT,
        "--csv",
        str(csv_path),
        "--output-dir",
        str(tmp_path),
        "--confidences",
        "0.90",
        "--densities",
        "10,1000",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(
        (tmp_path / "containment_assumption_report.json").read_text(encoding="utf-8")
    )
    assert report["demo"] == "demo-c-containment-assumption"
    assert report["synthetic"] is False
    assert report["source_table"]["source_rows"] == 6
    assert report["baseline_null_confidence"]["as_reported"]["label_counts"] == {
        "insufficient": 6
    }
    assert report["baseline_null_confidence"]["blind"]["label_counts"] == {
        "insufficient": 6
    }
    assert len(report["scenarios"]) == 4
    as_reported = [item for item in report["scenarios"] if item["view"] == "as_reported"]
    blind = [item for item in report["scenarios"] if item["view"] == "blind"]
    expected_counts = {"insufficient": 6}
    assert all(item["label_counts"] == expected_counts for item in as_reported)
    by_density = {item["density_per_deg2"]: item for item in as_reported}
    assert by_density[10.0]["crossmatch_decision_counts"].get("ambiguous", 0) > 0
    assert by_density[1000.0]["crossmatch_decision_counts"].get("p_chance_too_high", 0) > 0
    assert all(
        item["label_counts"] == {"insufficient": 6}
        and item["crossmatch_decision_counts"] == {"no_counterpart": 6}
        for item in blind
    )
    assert len(report["findings"]) == 3
    assert "已确认口径" in report["assumptions"]["notice"]
    assert (tmp_path / "containment_assumption_report.md").is_file()


def test_filled_comparison_script(tmp_path):
    csv_path = _write_csv(tmp_path / "wxt_sample.csv")
    result = _run(
        FILLED_SCRIPT,
        "--csv",
        str(csv_path),
        "--output-dir",
        str(tmp_path),
        "--density-per-deg2",
        "100",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(
        (tmp_path / "filled_comparison_report.json").read_text(encoding="utf-8")
    )
    assert report["demo"] == "demo-c-filled-comparison"
    assert report["synthetic"] is False
    assert report["assumptions"]["confidence"] == 0.9
    assert report["assumptions"]["density_per_deg2"] == 100.0
    assert "假设情景" in report["assumptions"]["notice"]
    modes = report["modes"]
    assert modes["as_reported"]["baseline_null_confidence"]["label_counts"] == {
        "insufficient": 6
    }
    assert modes["as_reported"]["filled"]["label_counts"] == {"insufficient": 6}
    assert modes["as_reported"]["filled"]["crossmatch_decision_counts"] == {
        "ambiguous": 1,
        "no_counterpart": 2,
        "p_chance_too_high": 3,
    }
    assert modes["blind"]["filled"]["label_counts"] == {"insufficient": 6}
    assert modes["blind"]["filled"]["typed_label_count"] == 0
    with (tmp_path / "filled_comparison_rows.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 6
    assert rows[0]["imputed_confidence"] == "0.9"
    assert rows[0]["assumed_density_per_deg2"] == "100"
    assert (tmp_path / "filled_comparison_report.md").is_file()


def test_preregistered_eval_script_reported_view(tmp_path):
    csv_path = _write_csv(tmp_path / "wxt_sample.csv")
    truth_path = _write_truth(tmp_path / "truth.csv")
    first_dir = tmp_path / "as_reported_1"
    second_dir = tmp_path / "as_reported_2"
    common_args = [
        "--csv",
        str(csv_path),
        "--truth-table",
        str(truth_path),
        "--view",
        "as_reported",
        "--confidence",
        "0.9",
        "--density",
        "10",
    ]
    first = _run(PREREG_SCRIPT, *common_args, "--output-dir", str(first_dir))
    second = _run(PREREG_SCRIPT, *common_args, "--output-dir", str(second_dir))
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    first_text = (first_dir / "preregistered_eval_as_reported_report.json").read_text(
        encoding="utf-8"
    )
    second_text = (second_dir / "preregistered_eval_as_reported_report.json").read_text(
        encoding="utf-8"
    )
    assert first_text == second_text
    report = json.loads(first_text)
    assert report["demo"] == "demo-c-preregistered-eval"
    assert report["synthetic"] is False
    assert report["view"] == "as_reported"
    assert report["parameters"] == {"confidence": 0.9, "density_per_deg2": 10.0}
    assert report["mapping_truth_type_to_expected_label"]["xrb"] == "known-XRB"
    counts = report["counts"]
    assert counts["source_rows"] == 6
    assert counts["verified_rows"] == 5
    assert counts["unverified_rows"] == 1
    assert counts["verified_sources"] == 4
    assert counts["truth_conflict_sources"] == []
    row = report["row_level"]
    assert row["n"] == 5
    assert row["correct"] == 0
    assert row["accuracy"] == 0.0
    assert row["accuracy_ci"] is not None
    assert 0.0 <= row["accuracy_ci"][0] <= row["accuracy"] <= row["accuracy_ci"][1] <= 1.0
    assert row["typed_coverage"] == 0.0
    assert row["abstention"] == 1.0
    assert row["confusion"]["known-XRB"]["insufficient"] == 2
    assert row["confusion"]["known-CV"]["insufficient"] == 1
    assert sum(cell for line in row["confusion"].values() for cell in line.values()) == 5
    assert row["per_class"]["known-XRB"]["precision"] is None
    source = report["source_level"]
    assert source["n"] == 4
    assert source["correct"] == 0
    assert source["accuracy"] == 0.0
    assert source["confusion"]["known-CV"]["insufficient"] == 1
    at_k = {item["k"]: item for item in report["precision_at_k"]}
    assert at_k[10]["effective_k"] == 6
    assert at_k[10]["positive_precision"] == 0.5
    assert at_k[10]["typed_rows"] == 0
    assert at_k[10]["typed_precision"] is None
    assert (first_dir / "preregistered_eval_as_reported_report.md").is_file()


def test_preregistered_eval_script_blind_view(tmp_path):
    csv_path = _write_csv(tmp_path / "wxt_sample.csv")
    truth_path = _write_truth(tmp_path / "truth.csv")
    result = _run(
        PREREG_SCRIPT,
        "--csv",
        str(csv_path),
        "--truth-table",
        str(truth_path),
        "--view",
        "blind",
        "--confidence",
        "0.9",
        "--density",
        "10",
        "--output-dir",
        str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(
        (tmp_path / "preregistered_eval_blind_report.json").read_text(encoding="utf-8")
    )
    assert report["view"] == "blind"
    assert report["mapping_truth_type_to_expected_label"]["xrb"] == "XRB-like"
    assert report["predictions_summary"]["label_counts"] == {"insufficient": 6}
    assert report["row_level"]["accuracy"] == 0.0
    assert report["row_level"]["typed_coverage"] == 0.0
    assert report["row_level"]["abstention"] == 1.0
    assert report["source_level"]["accuracy"] == 0.0
    at_k = {item["k"]: item for item in report["precision_at_k"]}
    assert at_k[10]["typed_rows"] == 0
    assert at_k[10]["typed_precision"] is None
    assert at_k[10]["positive_precision"] == 0.5


def _fits_bytes(hdul: fits.HDUList) -> bytes:
    buffer = io.BytesIO()
    hdul.writeto(buffer)
    return buffer.getvalue()


def _write_wxt_package(path: Path) -> Path:
    """Build a minimal two-source WXT package with PHA/RMF/LC products."""
    obs_id = "00100000001"
    stem = f"ep{obs_id}wxt10"
    primary = fits.PrimaryHDU()
    header = primary.header
    header["OBS_ID"] = obs_id
    header["DATE-OBS"] = "2026-12-16T03:52:06.984"
    header["DATE-END"] = "2026-12-16T05:40:24.184"
    header["RA_PNT"] = 10.0
    header["DEC_PNT"] = 20.0
    header["PA_PNT"] = 30.0
    header["INSTRUME"] = "WXT"
    columns = [
        fits.Column(name="NUMBER", format="J", array=np.array([1, 2], dtype=np.int32)),
        fits.Column(
            name="RA", format="D", unit="deg", array=np.array([10.1, 10.2], dtype=np.float64)
        ),
        fits.Column(
            name="DEC", format="D", unit="deg", array=np.array([20.1, 20.2], dtype=np.float64)
        ),
        fits.Column(
            name="POS_ERR",
            format="D",
            unit="deg",
            array=np.array([0.03, 0.05], dtype=np.float64),
        ),
        fits.Column(
            name="NET_RATE",
            format="E",
            unit="count/s",
            array=np.array([0.002, 0.004], dtype=np.float32),
        ),
        fits.Column(
            name="NET_COUNTS",
            format="E",
            unit="count",
            array=np.array([12.0, 24.0], dtype=np.float32),
        ),
        fits.Column(
            name="BKG_COUNTS",
            format="E",
            unit="count",
            array=np.array([1.0, 2.0], dtype=np.float32),
        ),
        fits.Column(
            name="EXPTIME",
            format="E",
            unit="s",
            array=np.array([6000.0, 6000.0], dtype=np.float32),
        ),
        fits.Column(
            name="SRC_SIGNIFICANCE",
            format="E",
            array=np.array([5.5, 6.5], dtype=np.float32),
        ),
        fits.Column(
            name="ELONGATION", format="E", array=np.array([1.1, 1.2], dtype=np.float32)
        ),
        fits.Column(
            name="CLASS_STAR", format="E", array=np.array([0.3, 0.4], dtype=np.float32)
        ),
    ]
    objects = fits.BinTableHDU.from_columns(columns, name="OBJECTS")
    channels = np.arange(500, dtype=np.int32)
    energies = np.arange(500, dtype=np.float64) * 0.01
    ebounds = fits.BinTableHDU.from_columns(
        [
            fits.Column(name="CHANNEL", format="J", array=channels),
            fits.Column(name="E_MIN", format="D", unit="keV", array=energies),
            fits.Column(name="E_MAX", format="D", unit="keV", array=energies + 0.01),
        ],
        name="EBOUNDS",
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            f"{stem}.cat",
            _fits_bytes(fits.HDUList([primary, objects])),
        )
        zf.writestr(
            f"{stem}.rmf",
            _fits_bytes(fits.HDUList([fits.PrimaryHDU(), ebounds])),
        )
        for number, (soft, hard) in enumerate(((80.0, 40.0), (40.0, 10.0)), start=1):
            counts = np.zeros(500, dtype=np.float32)
            counts[100] = soft  # 1.0-1.01 keV, inside 0.5-2 keV
            counts[250] = hard  # 2.5-2.51 keV, inside 2-4 keV
            spectrum = fits.BinTableHDU.from_columns(
                [
                    fits.Column(name="CHANNEL", format="J", array=channels),
                    fits.Column(name="COUNTS", format="E", array=counts),
                ],
                name="SPECTRUM",
            )
            zf.writestr(
                f"{stem}s{number}.pha",
                _fits_bytes(fits.HDUList([fits.PrimaryHDU(), spectrum])),
            )
        rate = fits.BinTableHDU.from_columns(
            [
                fits.Column(
                    name="TIME", format="D", unit="s", array=np.array([0.0, 1.0, 2.0, 3.0])
                ),
                fits.Column(
                    name="RATE", format="E", array=np.array([0.5, 0.7, 0.6, 0.4])
                ),
                fits.Column(
                    name="ERROR", format="E", array=np.array([0.1, 0.1, 0.1, 0.1])
                ),
            ],
            name="RATE",
        )
        zf.writestr(
            f"{stem}s1.lc",
            _fits_bytes(fits.HDUList([fits.PrimaryHDU(), rate])),
        )
    return path


def test_wxt_package_script_parses_and_screens(tmp_path):
    package_dir = tmp_path / "packages"
    package_dir.mkdir()
    zip_path = _write_wxt_package(package_dir / "ep00100000001wxtCMOS10l23v2_test.zip")
    output_dir = tmp_path / "out"
    result = _run(
        PACKAGE_SCRIPT,
        "--source",
        str(package_dir),
        "--output-dir",
        str(output_dir),
        "--confidence",
        "0.9",
        "--density-per-deg2",
        "0.001",
    )
    assert result.returncode == 0, result.stderr
    dataset = json.loads(
        (output_dir / "wxt_package_dataset.json").read_text(encoding="utf-8")
    )
    assert dataset["dataset_id"] == "ep-wxt-package-null"
    assert dataset["synthetic"] is False
    assert len(dataset["cases"]) == 2
    first = dataset["cases"][0]["candidate"]
    second = dataset["cases"][1]["candidate"]
    assert first["candidate_id"] == "EP-WXT-00100000001-10-1"
    assert second["candidate_id"] == "EP-WXT-00100000001-10-2"
    assert first["localization"]["radius_arcsec"] == pytest.approx(108.0)
    assert second["localization"]["radius_arcsec"] == pytest.approx(180.0)
    assert first["localization"]["confidence"] is None
    assert first["trigger_time"].startswith("2026-12-16T03:52:06.984")
    assert first["xray"]["hardness_ratio"] == pytest.approx(0.5)
    assert second["xray"]["hardness_ratio"] == pytest.approx(0.25)
    assert first["xray"]["flux_erg_cm2_s"] is None
    assert first["xray"]["duration_ks"] is None
    assert first["field"]["local_density_per_deg2"] is None
    assert first["flare_hit"] is None
    assert first["counterparts"] == []

    report = json.loads(
        (output_dir / "wxt_package_report.json").read_text(encoding="utf-8")
    )
    assert report["demo"] == "demo-c-wxt-package"
    assert report["synthetic"] is False
    assert len(report["packages"]) == 1
    assert len(report["detections"]) == 2
    assert report["detections"][0]["hardness"]["soft_counts"] == 80.0
    assert report["detections"][0]["hardness"]["hard_counts"] == 40.0
    assert report["detections"][0]["lightcurve"]["n_bins"] == 4
    assert report["detections"][1]["lightcurve"] is None
    assert report["packages"][0]["sha256"] == hashlib.sha256(zip_path.read_bytes()).hexdigest()
    null_mode = report["modes"]["package_null"]
    assert null_mode["label_counts"] == {"insufficient": 2}
    assert null_mode["crossmatch_decision_counts"] == {"confidence_undetermined": 2}
    assert null_mode["hard_rule_counts"] == {"none": 2}
    assert null_mode["typed_label_count"] == 0
    assert null_mode["rows"][0]["features"]["F02"]["hardness_ratio"] == pytest.approx(0.5)
    filled_mode = report["modes"]["assumed_filled"]
    assert filled_mode["dataset_id"] == "ep-wxt-package-c0.90-n0.001"
    assert filled_mode["label_counts"] == {"insufficient": 2}
    assert filled_mode["crossmatch_decision_counts"] == {"no_counterpart": 2}
    with (output_dir / "wxt_package_rows.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert rows[0]["hardness_ratio"] == "0.5000"
    assert rows[0]["package_null_label"] == "insufficient"
    assert (output_dir / "wxt_package_report.md").is_file()

    # The parsed dataset is valid Demo C input for the stock CLI.
    screening_out = output_dir / "screening_result.json"
    screened = _run(
        SCREEN_SCRIPT,
        "--dataset",
        str(output_dir / "wxt_package_dataset.json"),
        "-o",
        str(screening_out),
    )
    assert screened.returncode == 0, screened.stderr
    stored = json.loads(screening_out.read_text(encoding="utf-8"))
    assert stored["report"]["dataset_id"] == "ep-wxt-package-null"
    assert stored["report"]["label_counts"] == {"insufficient": 2}


def test_preregistered_eval_rejects_unknown_truth_candidate(tmp_path):
    csv_path = _write_csv(tmp_path / "wxt_sample.csv")
    truth_path = tmp_path / "bad_truth.csv"
    truth_path.write_text(
        "candidate_id,truth_type\nEP-DEMO-999,xrb\n", encoding="utf-8"
    )
    result = _run(
        PREREG_SCRIPT,
        "--csv",
        str(csv_path),
        "--truth-table",
        str(truth_path),
        "--view",
        "blind",
        "--confidence",
        "0.9",
        "--density",
        "10",
        "--output-dir",
        str(tmp_path),
    )
    assert result.returncode != 0
    assert "not in source table" in (result.stderr + result.stdout)
