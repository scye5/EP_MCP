"""Offline checks with invented normalized records."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from ep_mcp.models import Candidate, ProviderOutcome

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.fixture
def record() -> dict:
    return json.loads((FIXTURES / "synthetic_candidate.json").read_text())


def test_roundtrip(record):
    candidate = Candidate.model_validate(record)
    assert candidate.fluxes[0].value == 0
    assert candidate.duration_seconds is None
    assert candidate.event_epoch.value == "59000.000"
    assert candidate.provenance[0].retrieved_at.hour == 0
    assert Candidate.model_validate_json(candidate.model_dump_json()) == candidate


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("localization", "ra_deg"), 360),
        (("localization", "dec_deg"), -91),
        (("localization", "radius_arcsec"), 0),
        (("localization", "confidence"), 1.01),
        (("fluxes", 0, "band", "high_kev"), 0.1),
        (("fluxes", 0, "value"), float("nan")),
        (("provenance", 0, "retrieved_at"), "2026-01-01T00:00:00"),
        (("provenance",), []),
        (("duration_seconds",), -1),
    ],
)
def test_invalid(record, path, value):
    parent = record
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ValidationError):
        Candidate.model_validate(record)


def test_outcomes():
    data = json.loads((FIXTURES / "synthetic_outcome.json").read_text())
    for status in (
        "empty",
        "nondetection",
        "unavailable",
        "unsupported",
        "not_queried",
    ):
        outcome = ProviderOutcome.model_validate(dict(data, status=status))
        assert outcome.status == status
        assert outcome.coverage == "unknown"
    with pytest.raises(ValidationError):
        ProviderOutcome.model_validate(dict(data, status="successfully_failed"))


def test_canonical_json_is_stable_across_one_ulp():
    """两台机器算出的坐标可能差 1 ulp，指纹必须仍然相同。"""
    from ep_mcp.models import Record, canonical_record_json, quantize_floats

    mac = 2.052390140474207
    linux = 2.0523901404742073
    assert mac != linux
    assert quantize_floats(mac) == quantize_floats(linux)
    assert f"{quantize_floats(mac):.12g}" == f"{quantize_floats(linux):.12g}"

    class Sample(Record):
        dec_deg: float

    assert canonical_record_json(Sample(dec_deg=mac)) == canonical_record_json(
        Sample(dec_deg=linux)
    )


def test_quantization_keeps_small_fluxes():
    """量化不能把 1e-12 量级的流量抹成 0。"""
    from ep_mcp.models import quantize_floats

    flux = 1.2345678901234e-12
    rounded = quantize_floats(flux)
    assert rounded != 0.0
    assert rounded == pytest.approx(flux, rel=1e-11)
