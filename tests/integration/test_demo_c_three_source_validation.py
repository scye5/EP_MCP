"""Subprocess test for the three-source Demo C validation script."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "examples/demo_c_three_source_validation.py"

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
]
ROWS = [
    [
        "source", "ep001wxt1s1", "1", "OBS1", "68.835", "55.381", "2.20",
        "3.0e-10", "12.0", "2026-11-16 00:30:00", "AT 2019wey", "XRB",
        "LMXB", "['known_source']", "68.84", "55.39",
    ],
    [
        "source", "ep002wxt1s1", "2", "OBS2", "58.837", "31.037", "2.57",
        "4.94e-11", "12.231", "2026-11-18 09:10:43", "X Per", "XRB",
        "HMXB", "['known_source']", "58.846", "31.046",
    ],
]


def _write_csv(path: Path) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(ROWS)
    return path


def test_three_source_validation_script(tmp_path):
    csv_path = _write_csv(tmp_path / "wxt_sample.csv")
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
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
        (tmp_path / "three_source_validation_report.json").read_text(
            encoding="utf-8"
        )
    )
    assert report["demo"] == "demo-c-three-source-validation"
    assert report["synthetic"] is False
    assert report["assumptions"]["confidence"] == 0.9
    assert report["assumptions"]["density_per_deg2"] == 100.0
    assert [s["name"] for s in report["sources"]] == [
        "AT 2019wey",
        "X Per",
        "EP240309a",
    ]
    by_name = {s["name"]: s for s in report["sources"]}

    for name in ("AT 2019wey", "X Per"):
        source = by_name[name]
        assert source["in_local_table"] is True
        assert source["as_reported"]["rows"] == 1
        assert source["as_reported"]["label_counts"] == {"insufficient": 1}
        assert source["as_reported"]["hard_rule_counts"] == {"S4": 1}
        assert source["as_reported"]["crossmatch_decision_counts"] == {
            "p_chance_too_high": 1
        }
        assert source["blind"]["label_counts"] == {"insufficient": 1}
        assert source["literature"]

    ep = by_name["EP240309a"]
    assert ep["in_local_table"] is False
    assert ep["as_reported"]["label"] == "insufficient"
    assert ep["as_reported"]["hard_rule_id"] == "S4"
    assert ep["as_reported"]["crossmatch_decision"] == "p_chance_too_high"
    assert ep["blind"]["label"] == "insufficient"
    assert ep["detail"]["ra_deg"] == 178.57
    assert ep["detail"]["dec_deg"] == -50.29
    assert ep["detail"]["pos_err_arcmin"] == 2.1
    assert ep["detail"]["radius_arcsec"] == 126.0
    assert ep["detail"]["counterpart"]["separation_arcsec"] == 47.7
    assert ep["detail"]["significance"] is None
    assert any("ATel" in item["citation"] for item in ep["literature"])
    assert any("2507.08304" in item["arxiv"] for item in ep["literature"])

    assert (tmp_path / "three_source_validation_report.md").is_file()
