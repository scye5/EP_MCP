"""Subprocess test for the Demo C class/radial gap-audit script."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "examples/demo_c_gap_audit.py"

WXT_HEADER = [
    "src_name",
    "obs_id",
    "ra",
    "dec",
    "pos_err",
    "r_ra",
    "r_dec",
    "simbad_name",
]
FILLED_HEADER = [
    "candidate_id",
    "obs_id",
    "category",
    "classification",
    "expected_label",
    "as_reported_label",
    "blind_label",
    "as_reported_crossmatch",
    "as_reported_hard_rule",
]


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def _fixtures(tmp_path: Path) -> tuple[Path, Path]:
    wxt = _write_csv(
        tmp_path / "wxt.csv",
        WXT_HEADER,
        [
            # ~60 arcsec offset from the reference counterpart, pos_err = 2 arcmin
            ["ep-xrb-1", "O1", "100.0", "20.0", "2.0", "100.0", "20.016667", "AT 2019wey"],
            # ~144 arcsec offset, pos_err = 2 arcmin (q = 1.2)
            ["ep-cv-1", "O2", "150.0", "-30.0", "2.0", "150.0", "-30.04", "EP240309a"],
            # no reference counterpart
            ["ep-star-1", "O3", "200.0", "10.0", "2.0", "", "", ""],
        ],
    )
    filled = _write_csv(
        tmp_path / "filled.csv",
        FILLED_HEADER,
        [
            ["ep-xrb-1", "O1", "XRB", "LMXB", "known-XRB", "insufficient", "insufficient", "p_chance_too_high", "S4"],
            ["ep-cv-1", "O2", "CV", "IP", "known-CV", "insufficient", "insufficient", "p_chance_too_high", "S4"],
            ["ep-star-1", "O3", "Star", "Star", "", "insufficient", "insufficient", "no_counterpart", "S4"],
        ],
    )
    return wxt, filled


def test_gap_audit_script(tmp_path: Path) -> None:
    wxt, filled = _fixtures(tmp_path)
    out_dir = tmp_path / "out"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--csv",
            str(wxt),
            "--filled-rows",
            str(filled),
            "--output-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((out_dir / "gap_audit_report.json").read_text(encoding="utf-8"))
    md = (out_dir / "gap_audit_report.md").read_text(encoding="utf-8")
    rows = list(csv.DictReader((out_dir / "gap_audit_rows.csv").open(encoding="utf-8")))

    assert report["synthetic"] is False
    assert len(rows) == 3
    cat = report["category_audit"]
    assert cat["total_rows"] == 3
    assert cat["focus_classes"]["XRB"]["reliable_unique"] == 0
    assert cat["focus_classes"]["CV"]["expected_label_hits"] == 0
    assert cat["focus_classes"]["XRB"]["expected_typed_rows"] == 1
    assert cat["focus_classes"]["CV"]["expected_typed_rows"] == 1
    assert cat["all_classes"]["Star"]["expected_typed_rows"] == 0

    rad = report["radial_audit"]
    assert rad["n"] == 2
    assert rad["theta_arcsec"]["max"] > 100.0
    assert rad["containment"]["theta_le_1.0x_pos_err"] == 0.5
    assert rad["sigma_sys_required_for_90pct_arcsec"] > 0.0
    assert "None″" not in md
    assert "×31" not in md or "XRB" in md
    assert "G1" in md and "G7" in md
    assert rows[2]["theta_arcsec"] == ""
