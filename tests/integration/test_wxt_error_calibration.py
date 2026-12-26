"""Subprocess test for the FXT-anchored WXT pos_err calibration script."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "examples/wxt_error_calibration.py"
FXT_HEADER = [
    "Name",
    "Obs Info",
    "Target Name",
    "RA",
    "Dec",
    "RA Err<br>(arcsec)",
    "Dec Err<br>(arcsec)",
    "SNR",
    "Obs Start Time (UTC)",
]
WXT_HEADER = ["ra", "dec", "pos_err", "obs_time", "obs_id", "src_name", "significance", "detnam"]


def _run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        check=False,
    )


def _write_fxt(path: Path, anchors: list[dict[str, float | str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FXT_HEADER)
        for index, anchor in enumerate(anchors):
            obs_id = f"{index + 1:011d}"
            for detector, shift, snr in (("FXTA", 0.0, 50.0), ("FXTB", 0.0, 40.0)):
                writer.writerow(
                    [
                        f"EPF_TEST_{index:03d}",
                        f"{obs_id}{detector}0101FF01",
                        f"TARGET {index:03d}",
                        f"{float(anchor['ra']) + shift:.6f}",
                        f"{float(anchor['dec']):.6f}",
                        "1.0",
                        "1.0",
                        f"{snr - index * 0.1:.2f}",
                        str(anchor["time"]),
                    ]
                )


def _write_wxt(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(WXT_HEADER)
        for index, row in enumerate(rows):
            writer.writerow(
                [
                    f"{float(row['ra']):.6f}",
                    f"{float(row['dec']):.6f}",
                    f"{float(row['pos_err']):.4f}",
                    str(row["time"]),
                    f"9{index:010d}",
                    f"wxt_src_{index}",
                    "30.0",
                    "CMOS1",
                ]
            )


def _offset_position(ra: float, dec: float, theta_arcsec: float, phi: float) -> tuple[float, float]:
    dra_deg = theta_arcsec * math.cos(phi) / 3600.0 / math.cos(math.radians(dec))
    ddec_deg = theta_arcsec * math.sin(phi) / 3600.0
    return ra + dra_deg, dec + ddec_deg


def _calibration_fixture(tmp_path: Path, n_anchors: int = 300, seed: int = 20261225):
    rng = np.random.default_rng(seed)
    pos_err_arcmin = 2.0
    pos_err_arcsec = pos_err_arcmin * 60.0
    sigma_arcsec = pos_err_arcsec / 2.1460
    anchors: list[dict[str, float | str]] = []
    rows: list[dict[str, object]] = []
    for index in range(n_anchors):
        ra = 30.0 + (index % 20) * 1.7
        dec = -15.0 + (index // 20) * 1.3
        theta = sigma_arcsec * math.sqrt(-2.0 * math.log(1.0 - rng.random()))
        phi = float(rng.uniform(0.0, 2.0 * math.pi))
        wxt_ra, wxt_dec = _offset_position(ra, dec, theta, phi)
        time = "2026-12-21 03:00:00"
        anchors.append({"ra": ra, "dec": dec, "time": time})
        rows.append(
            {
                "ra": wxt_ra,
                "dec": wxt_dec,
                "pos_err": pos_err_arcmin,
                "time": "2026-12-21 04:00:00",
                "wxt_ra": wxt_ra,
            }
        )
    fxt_path = tmp_path / "fxt_src.csv"
    wxt_path = tmp_path / "wxt_src.csv"
    _write_fxt(fxt_path, anchors)
    _write_wxt(wxt_path, rows)
    empty_dir = tmp_path / "no_packages"
    empty_dir.mkdir()
    return fxt_path, wxt_path, empty_dir, pos_err_arcsec


def test_wxt_calibration_recovers_90pct_radius_from_injected_offsets(tmp_path):
    fxt_path, wxt_path, empty_dir, _ = _calibration_fixture(tmp_path)
    out_dir = tmp_path / "out"
    result = _run(
        SCRIPT,
        "--fxt-src",
        str(fxt_path),
        "--wxt-table",
        str(wxt_path),
        "--wxt-package-dir",
        str(empty_dir),
        "--output-dir",
        str(out_dir),
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((out_dir / "wxt_error_calibration_report.json").read_text(encoding="utf-8"))
    calibration = report["calibration"]
    assert calibration["status"] == "computed"
    assert calibration["stats"]["n_pairs"] == 300
    assert calibration["stats"]["containment_within_pos_err"] == pytest.approx(0.90, abs=0.05)
    assert calibration["stats"]["q_median"] == pytest.approx(0.548, abs=0.07)
    assert calibration["stats"]["q90"] == pytest.approx(1.0, abs=0.14)
    assert report["synthetic"] is False
    assert len(report["anchors"]) == 300
    # Re-run byte-identical (no timestamps in the report).
    out_second = tmp_path / "out2"
    second = _run(
        SCRIPT,
        "--fxt-src",
        str(fxt_path),
        "--wxt-table",
        str(wxt_path),
        "--wxt-package-dir",
        str(empty_dir),
        "--output-dir",
        str(out_second),
    )
    assert second.returncode == 0, second.stderr
    assert hashlib.sha256((out_dir / "wxt_error_calibration_report.json").read_bytes()).hexdigest() == hashlib.sha256(
        (out_second / "wxt_error_calibration_report.json").read_bytes()
    ).hexdigest()
    with (out_dir / "wxt_error_calibration_pairs.csv").open(encoding="utf-8") as handle:
        assert len(list(csv.DictReader(handle))) == 300
    assert (out_dir / "wxt_error_calibration_report.md").is_file()


def test_wxt_calibration_reports_not_computable_when_no_overlap(tmp_path):
    anchors = [
        {"ra": 86.0, "dec": 46.0, "time": "2026-12-20 23:39:04"},
        {"ra": 200.0, "dec": -10.0, "time": "2026-12-21 00:00:00"},
    ]
    far_ra, far_dec = _offset_position(86.0, 46.0, 600.0, 0.3)
    rows = [
        # too late: 30 h after the first FXT observation
        {"ra": 86.0, "dec": 46.0, "pos_err": 2.0, "time": "2026-12-22 05:39:04"},
        # too far: 10 arcmin = 5 x pos_err, although in time
        {"ra": far_ra, "dec": far_dec, "pos_err": 2.0, "time": "2026-12-21 00:00:00"},
        # second anchor has only a far-away WXT detection in time
        {"ra": 150.0, "dec": 10.0, "pos_err": 2.0, "time": "2026-12-21 01:00:00"},
    ]
    fxt_path = tmp_path / "fxt_src.csv"
    wxt_path = tmp_path / "wxt_src.csv"
    _write_fxt(fxt_path, anchors)
    _write_wxt(wxt_path, rows)
    empty_dir = tmp_path / "no_packages"
    empty_dir.mkdir()
    out_dir = tmp_path / "out"
    result = _run(
        SCRIPT,
        "--fxt-src",
        str(fxt_path),
        "--wxt-table",
        str(wxt_path),
        "--wxt-package-dir",
        str(empty_dir),
        "--output-dir",
        str(out_dir),
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((out_dir / "wxt_error_calibration_report.json").read_text(encoding="utf-8"))
    calibration = report["calibration"]
    assert calibration["status"] == "not_computable_no_overlapping_wxt_detection"
    assert calibration["pairs"] == []
    assert calibration["stats"] is None
    for item in calibration["per_anchor"]:
        assert item["n_candidates_in_constraints"] == 0
    first = calibration["per_anchor"][0]
    assert first["nearest_any"]["sep_arcsec"] == pytest.approx(0.0, abs=0.1)
    assert first["nearest_within_time"] is not None
    assert first["nearest_within_time"]["time_gap_hours"] == pytest.approx(0.35, abs=0.01)
    assert first["nearest_within_time"]["sep_arcsec"] == pytest.approx(600.0, abs=1.0)
    markdown = (out_dir / "wxt_error_calibration_report.md").read_text(encoding="utf-8")
    assert "无法计算" in markdown
    assert "not_computable_no_overlapping_wxt_detection" in markdown
    with (out_dir / "wxt_error_calibration_pairs.csv").open(encoding="utf-8") as handle:
        assert list(csv.DictReader(handle)) == []
