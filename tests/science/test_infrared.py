"""Synthetic AllWISE colour and validation-only literature checks."""

from pathlib import Path
from runpy import run_path

import pytest

from ep_mcp.services.infrared import photometry

diagnostics = run_path(
    str(Path(__file__).resolve().parents[2] / "benchmarks/compare_allwise_agn.py")
)["diagnostics"]

ROW = dict(
    source_id="synthetic ",
    ph_qual="AAAU",
    cc_flags="0000",
    ext_flg="0",
    w1_mag=12.0,
    w2_mag=11.0,
    w3_mag=8.0,
    w1_error=0.03,
    w2_error=0.04,
    w1_snr=20,
    w2_snr=20,
    w3_snr=20,
)


def test_measurements():
    p = photometry(ROW, 0)
    assert p.source_id == "synthetic" and p.w1_w2.value_mag == 1
    assert p.w1_w2.error_mag == pytest.approx(0.05) and p.w2_w3.error_mag is None
    assert not p.w1_w2.issues and not p.w2_w3.issues
    assert photometry(dict(ROW, w1_mag=0), 0).w1_w2.value_mag == -11
    assert photometry(dict(ROW, w1_mag=None), 0).w1_w2.value_mag is None


@pytest.mark.parametrize("code", ["U", "X", "Z", "?"])
def test_missing_and_limits_are_band_specific(code):
    p = photometry(dict(ROW, ph_qual="AA" + code + "U"), 0)
    assert p.w2_w3.value_mag is None and p.w2_w3.issues
    assert p.w1_w2.value_mag == 1


def test_artifacts_and_extensions():
    p = photometry(dict(ROW, cc_flags="h0P0", ph_qual="BAAU", ext_flg="4"), 0)
    assert "W1:contaminated=h" in p.w1_w2.issues and "W1:ph_qual=B" in p.w1_w2.issues
    assert "W3:possible_artifact=P" in p.w2_w3.issues
    assert "extension_flag" in p.w2_w3.issues
    assert photometry(dict(ROW, cc_flags="0"), 0).w1_w2.issues


def test_literature_checks_are_not_production_classification():
    assert all(diagnostics(ROW).values())
    assert all(x is None for x in diagnostics(dict(ROW, cc_flags="0h00")).values())
    assert diagnostics(dict(ROW, w1_mag=11.8))["stern_colour"]
    assert not diagnostics(dict(ROW, w1_mag=11.65))["assef_r90_colour"]
    assert not diagnostics(dict(ROW, w1_mag=15.75, w2_mag=15.0))["assef_r90_colour"]
    assert diagnostics(dict(ROW, ext_flg="1"))["assef_r90_colour"] is None
    assert not diagnostics(dict(ROW, w3_mag=10.0))["mateos_wedge"]
    assert diagnostics(dict(ROW, w3_snr=2))["mateos_wedge"] is None
