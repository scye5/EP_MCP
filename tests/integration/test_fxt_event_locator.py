"""Subprocess test for the FXT event-table locator added on 2026-12-24."""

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
LOCATOR_SCRIPT = ROOT / "examples/fxt_event_locator.py"

CDELT = 0.002685739662709
CRVAL = (10.0, 20.0)
CRPIX = (300.5, 300.5)


def _run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        check=False,
    )


def _event_fits(detector: str, cluster_offset: float = 0.0) -> bytes:
    n_cluster = 25
    cluster_x = 300.5 + cluster_offset + np.linspace(-0.2, 0.2, n_cluster)
    cluster_y = 300.5 + np.linspace(-0.2, 0.2, n_cluster)
    bg_x = np.array([350.2, 360.2, 370.2, 380.2, 390.2, 400.2, 410.2, 420.2, 150.2, 160.2])
    bg_y = np.array([350.2, 360.2, 370.2, 380.2, 390.2, 400.2, 410.2, 420.2, 150.2, 160.2])
    x = np.concatenate([cluster_x, bg_x])
    y = np.concatenate([cluster_y, bg_y])
    n = len(x)
    time = np.arange(n, dtype=float)
    columns = [
        fits.Column(name="TIME", format="D", unit="s", array=time),
        fits.Column(name="CCDFRAME", format="J", array=np.ones(n, dtype=int)),
        fits.Column(name="RAWX", format="I", unit="pixel", array=np.full(n, 300, dtype=np.int16)),
        fits.Column(name="RAWY", format="I", unit="pixel", array=np.full(n, 300, dtype=np.int16)),
        fits.Column(name="DETX", format="I", unit="pixel", array=np.full(n, 200, dtype=np.int16)),
        fits.Column(name="DETY", format="I", unit="pixel", array=np.full(n, 200, dtype=np.int16)),
        fits.Column(name="X", format="D", unit="pixel", array=x),
        fits.Column(name="Y", format="D", unit="pixel", array=y),
        fits.Column(name="CHANNEL", format="J", unit="chan", array=np.full(n, 100, dtype=int)),
        fits.Column(name="PI", format="J", unit="chan", array=np.full(n, 100, dtype=int)),
        fits.Column(name="ENG", format="D", unit="energy", array=np.full(n, 1.0, dtype=float)),
        fits.Column(name="GRADE", format="I", array=np.zeros(n, dtype=np.int16)),
        fits.Column(name="STATUS", format="16X", array=np.zeros((n, 2), dtype=np.uint8)),
        fits.Column(name="FLAG", format="B", unit="flag", array=np.zeros(n, dtype=np.uint8)),
    ]
    events = fits.BinTableHDU.from_columns(columns, name="EVENTS")
    header = events.header
    header["OBJECT"] = "EP J0000+2000"
    header["RA_OBJ"] = 10.01
    header["DEC_OBJ"] = 20.01
    header["RA_PNT"] = CRVAL[0]
    header["DEC_PNT"] = CRVAL[1]
    header["PA_PNT"] = 0.0
    for index, (ctype, crval, cdelt) in (
        (7, ("RA---TAN", CRVAL[0], -CDELT)),
        (8, ("DEC--TAN", CRVAL[1], CDELT)),
    ):
        header[f"TCTYP{index}"] = ctype
        header[f"TCRPX{index}"] = CRPIX[0]
        header[f"TCRVL{index}"] = crval
        header[f"TCDLT{index}"] = cdelt
        header[f"TCUNI{index}"] = "deg"
    gti = fits.BinTableHDU.from_columns(
        [
            fits.Column(name="START", format="D", unit="s", array=[0.0]),
            fits.Column(name="STOP", format="D", unit="s", array=[100.0]),
        ],
        name="GTI",
    )
    gti.header["DETNAM"] = f"FXT{detector}"
    gti.header["OBJECT"] = "EP J0000+2000"
    gti.header["DATE-OBS"] = "2026-12-20T23:39:04.000"
    gti.header["EXPOSURE"] = 100.0
    hdul = fits.HDUList(
        [fits.PrimaryHDU(), events, gti, fits.BinTableHDU.from_columns(
            [fits.Column(name="TIME", format="D", array=[0.0])], name="BADPIX"
        )]
    )
    buffer = io.BytesIO()
    hdul.writeto(buffer, overwrite=True)
    return buffer.getvalue()


def _write_fxt_zip(path: Path) -> None:
    inner_buffer = io.BytesIO()
    with zipfile.ZipFile(inner_buffer, "w") as inner:
        for det in ("a", "b"):
            inner.writestr(
                f"fxt/products/fxt_{det}_00000000001_ff_01_po_cl_test.fits",
                _event_fits(det.upper()),
            )
    inner_bytes = inner_buffer.getvalue()
    with zipfile.ZipFile(path, "w") as outer:
        outer.writestr(
            "ep_fxt_00000000001_FXTA_01_20261224_000000.zip", inner_bytes
        )
        outer.writestr(
            "ep_fxt_00000000001_FXTB_01_20261224_000001.zip", inner_bytes
        )


def test_fxt_event_locator_projects_and_matches_detectors(tmp_path):
    zip_path = tmp_path / "FXT_test.zip"
    _write_fxt_zip(zip_path)
    out_dir = tmp_path / "out"
    first = _run(LOCATOR_SCRIPT, "--source", str(zip_path), "--output-dir", str(out_dir))
    assert first.returncode == 0, first.stderr
    report = json.loads((out_dir / "fxt_locator_report.json").read_text(encoding="utf-8"))
    assert report["demo"] == "fxt-event-locator"
    assert report["synthetic"] is False
    assert len(report["observations"]) == 2
    assert {item["detector"] for item in report["observations"]} == {"FXTA", "FXTB"}
    assert report["observations"][0]["wcs"]["pixel_scale_arcsec"] == pytest.approx(
        0.002685739662709 * 3600.0
    )
    assert report["duplicate_detector_records"]
    main = report["observations"][0]["sources"][0]
    assert main["counts"] == 25
    assert main["ra_deg"] == pytest.approx(10.0, abs=0.01)
    assert main["dec_deg"] == pytest.approx(20.0, abs=0.01)
    pair = report["detector_pairs"][0]
    assert pair["main_source_sep_arcsec"] < 2.0
    assert len(pair["pairs"]) == 1
    assert len(report["observations"][0]["sources"]) == 1
    with (out_dir / "fxt_locator_rows.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert (out_dir / "fxt_locator_report.md").is_file()
    # Same input, same parameters -> byte-identical report (no timestamps).
    out_second = tmp_path / "out2"
    second = _run(
        LOCATOR_SCRIPT, "--source", str(zip_path), "--output-dir", str(out_second)
    )
    assert second.returncode == 0, second.stderr
    first_bytes = (out_dir / "fxt_locator_report.json").read_bytes()
    second_bytes = (out_second / "fxt_locator_report.json").read_bytes()
    assert hashlib.sha256(first_bytes).hexdigest() == hashlib.sha256(second_bytes).hexdigest()

