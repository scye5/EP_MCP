"""Run the Demo B example and the task-set runner as subprocesses."""

import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO_B_SCRIPT = ROOT / "examples/demo_b_context_package.py"
DEMO_C_COMPARISON_SCRIPT = ROOT / "examples/demo_c_comparison.py"
DEMO_C_REAL_COMPARISON_SCRIPT = ROOT / "examples/demo_c_real_comparison.py"
TASK_SET_SCRIPT = ROOT / "examples/evaluate_task_set.py"
TASK_SET = ROOT / "benchmarks/task_set/tasks.json"


def test_demo_b_context_package_script(tmp_path):
    output = tmp_path / "context_package.json"
    result = subprocess.run(
        [sys.executable, str(DEMO_B_SCRIPT), "-o", str(output)],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    package = json.loads(output.read_text(encoding="utf-8"))
    assert package["demo"] == "demo-b-source-context"
    assert package["synthetic"] is True
    assert package["candidate_id"] == "SIM-001"
    candidate = package["context"]["candidate"]
    assert candidate["candidate_id"] == "SIM-001"
    assert candidate["ra_deg"] == 2.0 and candidate["dec_deg"] == -4.0
    assert candidate["reported_radius_arcsec"] == 90.0
    assert candidate["adopted_radius_arcsec"] == 210.0
    assert package["context"]["counterparts"]["counterpart_count"] == 1
    assert package["context"]["historical_xray"]["measurement_count"] == 5
    assert len(package["context"]["gcn"]["circulars"]) == 1
    assert len(package["context"]["fxt_followup"]["source_measurements"]) == 1
    coverage = package["context"]["ep_public_coverage"]
    assert coverage["coverage_status"] == "covered"
    assert coverage["covered_wall_time_s"] == 180.0
    assert len(package["tool_calls"]) == 8
    assert all(call["status"] == "ok" for call in package["tool_calls"])
    assert all(call["synthetic"] is True for call in package["tool_calls"])


def test_task_set_runner_reports_all_tasks_passed(tmp_path):
    tasks = json.loads(TASK_SET.read_text(encoding="utf-8"))
    ids = [task["id"] for task in tasks["tasks"]]
    assert len(ids) == len(set(ids)) == 24
    result = subprocess.run(
        [sys.executable, str(TASK_SET_SCRIPT), "--output-dir", str(tmp_path)],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(
        (tmp_path / "evaluation_report.json").read_text(encoding="utf-8")
    )
    assert report["task_set_id"] == "ep-mcp-taskset-v1"
    assert report["synthetic"] is True
    metrics = {metric["name"]: metric for metric in report["metrics"]}
    assert set(metrics) == {
        "tool_call_success_rate",
        "data_correctness",
        "parameter_extraction_rate",
        "end_to_end_success_rate",
    }
    assert all(metric["value"] == 1.0 for metric in metrics.values())
    assert metrics["tool_call_success_rate"]["numerator"] == 27
    assert metrics["data_correctness"]["numerator"] == 85
    assert metrics["end_to_end_success_rate"]["denominator"] == 24
    assert all(task["passed"] for task in report["tasks"])
    assert (tmp_path / "evaluation_report.md").is_file()


def test_demo_c_comparison_script(tmp_path):
    result = subprocess.run(
        [sys.executable, str(DEMO_C_COMPARISON_SCRIPT), "--output-dir", str(tmp_path)],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    comparison = json.loads(
        (tmp_path / "comparison_report.json").read_text(encoding="utf-8")
    )
    assert comparison["demo"] == "demo-c-comparison"
    assert comparison["synthetic"] is True
    assert comparison["total"] == 30
    assert comparison["label_correct"] == 28
    assert comparison["counterpart_checked"] == 28
    assert comparison["counterpart_correct"] == 27
    assert len(comparison["category_summary"]) == 7
    assert len(comparison["robustness_pairs"]) == 2
    assert all(pair["label_stable"] for pair in comparison["robustness_pairs"])
    assert len(comparison["real_source_comparisons"]) == 3
    assert (tmp_path / "comparison_report.md").is_file()


def test_demo_c_real_comparison_script(tmp_path):
    csv_path = tmp_path / "wxt_sample.csv"
    header = [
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
    rows = [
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
            "source", "ep004wxt1s1", "4", "OBS4", "120.0", "-20.0", "3.0",
            "1.0e-11", "5.5", "2026-11-19 00:30:00", "", "Unverified",
            "Unverified", "[]", "", "", "",
        ],
        [
            "cosmic_ray", "ep005wxt1s1", "5", "OBS5", "0", "0", "0", "0", "0",
            "2026-11-19 00:30:00", "", "", "", "[]", "", "", "",
        ],
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)

    result = subprocess.run(
        [
            sys.executable,
            str(DEMO_C_REAL_COMPARISON_SCRIPT),
            "--csv",
            str(csv_path),
            "--output-dir",
            str(tmp_path),
        ],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(
        (tmp_path / "real_comparison_report.json").read_text(encoding="utf-8")
    )
    assert report["demo"] == "demo-c-real-comparison"
    assert report["source_table"]["total_rows"] == 5
    assert report["source_table"]["source_rows"] == 4
    as_reported = report["modes"]["as_reported"]
    blind = report["modes"]["blind"]
    assert as_reported["synthetic"] is False
    assert as_reported["label_counts"] == {"insufficient": 4}
    assert as_reported["expected_checked"] == 3
    assert as_reported["expected_matched"] == 0
    assert as_reported["crossmatch_decision_counts"] == {
        "confidence_undetermined": 4
    }
    assert blind["label_counts"] == {"insufficient": 4}
    assert blind["typed_label_count"] == 0
    assert blind["expected_matched"] == 0
    assert len(report["verification_sources"]) == 3
    assert (tmp_path / "real_comparison_report.md").is_file()
    rows_text = (tmp_path / "real_comparison_rows.csv").read_text(
        encoding="utf-8"
    )
    assert len(rows_text.splitlines()) == 5
