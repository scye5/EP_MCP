"""End-to-end screening behaviour when localization confidence is undetermined."""

import pytest

from ep_mcp.models.screening import (
    CounterpartEntry,
    FieldContext,
    GaiaMeasurement,
    ScreeningCandidate,
    ScreeningLocalization,
    XRayProperties,
)
from ep_mcp.services.screening import ScreeningService, scientific_value


def _candidate() -> ScreeningCandidate:
    return ScreeningCandidate(
        candidate_id="EP-REAL-001",
        trigger_time="2026-11-18T09:10:43Z",
        localization=ScreeningLocalization(
            ra_deg=77.663, dec_deg=16.517, radius_arcsec=156.0, confidence=None
        ),
        xray=XRayProperties(flux_erg_cm2_s=3.0e-11),
        field=FieldContext(local_density_per_deg2=10.0, optical_limit_mag=21.5),
        counterparts=[
            CounterpartEntry(
                entry_id="c1",
                catalog="Gaia DR3",
                catalog_id="1",
                ra_deg=77.663,
                dec_deg=16.517,
                gaia=GaiaMeasurement(g_mag=17.0),
            )
        ],
    )


class _Repository:
    dataset_id = "undetermined-confidence-case"
    synthetic = False

    def __init__(self) -> None:
        self.candidate = _candidate()

    def list_candidates(self) -> list[ScreeningCandidate]:
        return [self.candidate]

    def get_candidate(self, candidate_id: str) -> ScreeningCandidate | None:
        return self.candidate if candidate_id == self.candidate.candidate_id else None

    def evaluation_cases(self) -> list:
        return []


def test_undetermined_confidence_is_reported_not_assumed():
    run = ScreeningService(_Repository()).screen()
    assert len(run.dossiers) == 1
    dossier = run.dossiers[0]
    assert dossier.synthetic is False
    assert dossier.candidate.localization.confidence is None
    assert dossier.crossmatch.decision == "confidence_undetermined"
    assert dossier.crossmatch.sigma_ep_arcsec is None
    assert dossier.crossmatch.match_radius_arcsec is None
    assert dossier.crossmatch.p_chance is None
    assert dossier.matches == []
    assert dossier.selected_entry_ids == []
    assert dossier.features["F00"]["decision"] == "confidence_undetermined"
    assert "p_chance" not in dossier.features["F00"]
    assert dossier.verdict.label == "insufficient"
    assert dossier.verdict.tier == "insufficient"
    assert dossier.verdict.score is None
    assert dossier.verdict.matched_entry_id is None
    assert dossier.verdict.recommended_action == "obtain_missing_data"
    assert any("包含概率未定" in reason for reason in dossier.verdict.reasons)
    assert any("undetermined" in note for note in dossier.limitations)
    row = run.report.rows[0]
    assert row.label == "insufficient"
    assert row.matched_entry_id is None


def test_scientific_value_converts_parallax_mas_to_kpc() -> None:
    candidate = ScreeningCandidate(
        candidate_id="EP-REAL-002",
        localization=ScreeningLocalization(
            ra_deg=10.0, dec_deg=10.0, radius_arcsec=210.0, confidence=None
        ),
        field=FieldContext(local_density_per_deg2=1.0),
    )
    for parallax_mas, proximity in ((1.0, 1.0), (0.2, 0.6), (0.05, 0.1)):
        primary = CounterpartEntry(
            entry_id="c1",
            catalog="Gaia DR3",
            catalog_id="1",
            ra_deg=10.0,
            dec_deg=10.0,
            gaia=GaiaMeasurement(parallax_mas=parallax_mas),
        )
        # No flux or variability: value is the proximity term alone.
        assert scientific_value(candidate, primary) == pytest.approx(proximity * 0.2)


def test_missing_local_density_is_kept_null_without_confidence():
    repository = _Repository()
    repository.candidate = repository.candidate.model_copy(
        update={"field": FieldContext(local_density_per_deg2=None)}
    )
    run = ScreeningService(repository).screen()
    dossier = run.dossiers[0]
    assert dossier.candidate.field.local_density_per_deg2 is None
    assert dossier.crossmatch.local_density_per_deg2 is None
    assert dossier.crossmatch.decision == "confidence_undetermined"
    assert dossier.verdict.label == "insufficient"


def test_missing_density_keeps_the_confirmed_radius_but_withholds_classification():
    repository = _Repository()
    candidate = repository.candidate.model_copy(
        update={
            "localization": repository.candidate.localization.model_copy(
                update={"confidence": 0.9}
            ),
            "field": FieldContext(local_density_per_deg2=None),
        }
    )
    repository.candidate = candidate
    dossier = ScreeningService(repository).screen().dossiers[0]
    assert dossier.crossmatch.decision == "density_unavailable"
    assert dossier.crossmatch.base_localization.confidence == 0.9
    assert dossier.crossmatch.p_chance is None
    assert dossier.crossmatch.n_within_radius is None
    assert "has_counterpart" not in dossier.features["F00"]
    assert dossier.verdict.label == "insufficient"
