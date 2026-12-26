"""Demo C screening pipeline: crossmatch -> evidence -> rules -> ranked dossier."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Protocol

from ep_mcp.models.screening import (
    CounterpartEntry,
    EvaluationCase,
    EvidenceRecord,
    Label,
    RankingRow,
    ScreeningCandidate,
    ScreeningDataset,
    ScreeningDossier,
    ScreeningReport,
    ScreeningResult,
    Verdict,
)
from ep_mcp.services.crossmatch import CrossmatchOutcome, evaluate_counterparts
from ep_mcp.services.rule_engine import DemoCRules, RuleDecision, decide, load_rules
from ep_mcp.services.screening_evidence import build_features

DEMO_C_LIMITATIONS = (
    "Provisional rule-based ranking, not a scientific classification; every label requires human review.",
    "WXT-only localization (1-3 arcmin) cannot identify a unique counterpart; outputs degrade to candidate lists or insufficient.",
    "Scores depend on the versioned rule weights in demo_c_rules.yaml and on the reported background density.",
    "Missing features are excluded from the score denominator and reported; no missing value is filled by default.",
)


class ScreeningInputError(ValueError):
    """A user-facing Demo C screening request error."""


class ScreeningRepository(Protocol):
    dataset_id: str
    synthetic: bool

    def list_candidates(self) -> list[ScreeningCandidate]: ...
    def get_candidate(self, candidate_id: str) -> ScreeningCandidate | None: ...
    def evaluation_cases(self) -> list[EvaluationCase]: ...


class FixtureScreeningRepository:
    """In-memory repository backed by the bundled or a supplied Demo C dataset."""

    def __init__(self, dataset: ScreeningDataset):
        self.dataset = dataset
        self.dataset_id = dataset.dataset_id
        self.synthetic = dataset.synthetic
        self._cases = {case.candidate.candidate_id: case for case in dataset.cases}
        if len(self._cases) != len(dataset.cases):
            raise ValueError("Demo C dataset contains duplicate candidate IDs")

    @classmethod
    def from_path(cls, path: Path) -> FixtureScreeningRepository:
        return cls(
            ScreeningDataset.model_validate_json(path.read_text(encoding="utf-8"))
        )

    @classmethod
    def bundled(cls) -> FixtureScreeningRepository:
        resource = files("ep_mcp.services").joinpath("data/demo_c_cases.json")
        return cls(
            ScreeningDataset.model_validate_json(resource.read_text(encoding="utf-8"))
        )

    def list_candidates(self) -> list[ScreeningCandidate]:
        return [case.candidate for case in self.dataset.cases]

    def get_candidate(self, candidate_id: str) -> ScreeningCandidate | None:
        case = self._cases.get(candidate_id)
        return case.candidate if case is not None else None

    def evaluation_cases(self) -> list[EvaluationCase]:
        return list(self.dataset.cases)


@dataclass(frozen=True)
class _InternalDossier:
    dossier: ScreeningDossier
    decision: RuleDecision
    primary: CounterpartEntry | None


def scientific_value(
    candidate: ScreeningCandidate, primary: CounterpartEntry | None
) -> float:
    """Ranking-only science value in [0, 1]: flux, variability and proximity."""
    flux = candidate.xray.flux_erg_cm2_s
    flux_term = (
        max(0.0, min(1.0, (math.log10(flux) + 12.5) / 2.5))
        if flux is not None and flux > 0
        else 0.0
    )
    amplitude = (
        primary.lightcurve.amplitude_mag
        if primary is not None and primary.lightcurve is not None
        else None
    )
    variability_term = (
        max(0.0, min(1.0, amplitude / 4.0)) if amplitude is not None else 0.0
    )
    proximity_term = 0.1
    if (
        primary is not None
        and primary.gaia is not None
        and primary.gaia.parallax_mas is not None
        and primary.gaia.parallax_mas > 0
    ):
        # d(kpc) = 1 / parallax(mas); same convention as feature F05.
        distance_kpc = 1.0 / primary.gaia.parallax_mas
        proximity_term = (
            1.0
            if distance_kpc < 2.0
            else 0.6
            if distance_kpc < 8.0
            else 0.3
            if distance_kpc < 20.0
            else 0.1
        )
    value = 0.5 * flux_term + 0.3 * variability_term + 0.2 * proximity_term
    return round(max(0.0, min(1.0, value)), 4)


def _evidence_line(record: EvidenceRecord) -> str:
    sign = "+" if record.verdict == "+" else "-"
    if record.weight == 0:
        badge = f"[{sign} hard rule]"
    else:
        weight = (
            int(record.weight) if float(record.weight).is_integer() else record.weight
        )
        badge = f"[{sign}{weight}]"
    threshold = f"; threshold: {record.threshold}" if record.threshold else ""
    return f"{record.rule_id} {record.feature_name}{threshold} {badge}"


def _rank_score(decision: RuleDecision, value: float) -> float | None:
    if decision.score is None or decision.completeness is None:
        return None
    return round(
        0.5 * decision.score + 30.0 * decision.completeness + 20.0 * value,
        2,
    )


class ScreeningService:
    """Deterministic Demo C pipeline; no network access and no LLM in the decision path."""

    def __init__(
        self, repository: ScreeningRepository, rules: DemoCRules | None = None
    ) -> None:
        self.repository = repository
        self.rules = rules or load_rules()

    def _evaluate(self, candidate: ScreeningCandidate) -> _InternalDossier:
        base, base_source = candidate.base_localization()
        outcome: CrossmatchOutcome = evaluate_counterparts(
            base,
            candidate.counterparts,
            candidate.field.local_density_per_deg2,
            self.rules.crossmatch,
            base_source=base_source,
        )
        entries = {entry.entry_id: entry for entry in candidate.counterparts}
        primary = (
            entries.get(outcome.summary.entry_id_best)
            if outcome.summary.entry_id_best is not None
            else None
        )
        features, notes = build_features(
            candidate, outcome.summary, outcome.matches, entries, primary, self.rules
        )
        decision = decide(self.rules, features)
        value = scientific_value(candidate, primary)
        rank_score = _rank_score(decision, value)
        verdict = Verdict(
            label=decision.label,
            tier=decision.tier,
            score=decision.score,
            completeness=decision.completeness,
            score_xrb=decision.score_xrb,
            score_cv=decision.score_cv,
            completeness_xrb=decision.completeness_xrb,
            completeness_cv=decision.completeness_cv,
            rank_score=rank_score,
            scientific_value=value,
            counterpart_ambiguous=decision.counterpart_ambiguous,
            matched_entry_id=outcome.summary.entry_id_best,
            recommended_action=decision.recommended_action,
            reasons=decision.reasons,
            hard_rule_id=decision.hard_rule_id,
        )
        limitations = [*DEMO_C_LIMITATIONS, *notes]
        dossier = ScreeningDossier(
            rules_version=self.rules.version,
            synthetic=self.repository.synthetic,
            candidate=candidate,
            crossmatch=outcome.summary,
            matches=outcome.matches,
            selected_entry_ids=[match.entry_id for match in outcome.selected],
            features=features,
            evidence=decision.evidence,
            missing=decision.missing,
            verdict=verdict,
            limitations=limitations,
        )
        return _InternalDossier(dossier=dossier, decision=decision, primary=primary)

    def screen(
        self,
        *,
        candidate_ids: Sequence[str] | None = None,
        labels: Sequence[Label] | None = None,
        minimum_score: float | None = None,
        limit: int | None = None,
    ) -> ScreeningResult:
        candidates = self.repository.list_candidates()
        if candidate_ids is not None:
            index = {candidate.candidate_id: candidate for candidate in candidates}
            selected: list[ScreeningCandidate] = []
            for candidate_id in candidate_ids:
                candidate = index.get(candidate_id)
                if candidate is None:
                    raise ScreeningInputError(
                        f"Unknown Demo C candidate_id: {candidate_id}"
                    )
                selected.append(candidate)
            candidates = selected

        internal = [self._evaluate(candidate) for candidate in candidates]
        internal.sort(
            key=lambda item: (
                item.dossier.verdict.rank_score is None,
                -(item.dossier.verdict.rank_score or 0.0),
                item.dossier.candidate.candidate_id,
            )
        )
        ranked: list[_InternalDossier] = []
        for rank, item in enumerate(internal, 1):
            verdict = item.dossier.verdict.model_copy(update={"rank": rank})
            dossier = item.dossier.model_copy(update={"verdict": verdict})
            ranked.append(
                _InternalDossier(
                    dossier=dossier, decision=item.decision, primary=item.primary
                )
            )

        filtered = ranked
        if labels is not None:
            wanted = set(labels)
            filtered = [
                item for item in filtered if item.dossier.verdict.label in wanted
            ]
        if minimum_score is not None:
            filtered = [
                item
                for item in filtered
                if item.dossier.verdict.score is not None
                and item.dossier.verdict.score >= minimum_score
            ]
        if limit is not None:
            filtered = filtered[:limit]

        rows: list[RankingRow] = []
        dossiers: list[ScreeningDossier] = []
        counts: dict[str, int] = {}
        for item in filtered:
            dossier = item.dossier
            verdict = dossier.verdict
            counts[verdict.label] = counts.get(verdict.label, 0) + 1
            positive = sorted(
                (record for record in dossier.evidence if record.verdict == "+"),
                key=lambda record: (-record.weight, record.rule_id),
            )
            reverse = [record for record in dossier.evidence if record.verdict == "-"]
            reverse.sort(
                key=lambda record: (
                    record.weight >= 0,
                    -abs(record.weight),
                    record.rule_id,
                )
            )
            rows.append(
                RankingRow(
                    rank=verdict.rank or 1,
                    candidate_id=dossier.candidate.candidate_id,
                    name=dossier.candidate.name,
                    label=verdict.label,
                    tier=verdict.tier,
                    score=verdict.score,
                    completeness=verdict.completeness,
                    rank_score=verdict.rank_score,
                    key_evidence=[_evidence_line(record) for record in positive[:2]],
                    reverse_evidence=[_evidence_line(record) for record in reverse[:1]],
                    missing_count=len(dossier.missing),
                    recommended_action=verdict.recommended_action,
                    counterpart_ambiguous=verdict.counterpart_ambiguous,
                    matched_entry_id=verdict.matched_entry_id,
                )
            )
            dossiers.append(dossier)

        warnings: list[str] = []
        if self.repository.synthetic:
            warnings.append(
                f"Dataset {self.repository.dataset_id} is a synthetic evaluation fixture; "
                "results are not live EP or archive measurements."
            )
        warnings.append(
            f"Rule book demo_c_rules.yaml version {self.rules.version}; "
            "change thresholds there, not in code."
        )
        report = ScreeningReport(
            rules_version=self.rules.version,
            dataset_id=self.repository.dataset_id,
            synthetic=self.repository.synthetic,
            total_candidates=len(ranked),
            returned=len(rows),
            label_counts=counts,
            rows=rows,
            warnings=warnings,
        )
        return ScreeningResult(report=report, dossiers=dossiers)
