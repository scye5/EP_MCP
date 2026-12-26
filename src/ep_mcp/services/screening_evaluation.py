"""Metrics and baseline comparison for the Demo C evaluation dataset."""

from __future__ import annotations

import math
import time
from collections import defaultdict

from ep_mcp.models import Record, Text
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.screening import (
    CounterpartEntry,
    EvaluationCase,
    Label,
    ScreeningCandidate,
    ScreeningDossier,
    ScreeningResult,
)
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.screening import ScreeningRepository, ScreeningService


class Metric(Record):
    name: Text
    value: float
    target: float | None = None
    passed: bool | None = None
    definition: Text


def wilson_interval(
    successes: int, trials: int, z: float = 1.959963984540054
) -> tuple[float, float] | None:
    """Wilson score interval for a binomial proportion (95% by default).

    Returns ``None`` when ``trials`` is zero; bounds are clipped to [0, 1].
    """
    if trials < 0:
        raise ValueError("trials must be non-negative")
    if successes < 0 or successes > trials:
        raise ValueError("successes must lie in [0, trials]")
    if trials == 0:
        return None
    p = successes / trials
    z2 = z * z
    denominator = 1.0 + z2 / trials
    centre = (p + z2 / (2.0 * trials)) / denominator
    half = (z / denominator) * math.sqrt(
        p * (1.0 - p) / trials + z2 / (4.0 * trials * trials)
    )
    return (max(0.0, centre - half), min(1.0, centre + half))


class CaseOutcome(Record):
    candidate_id: Text
    category: Text
    expected_label: Label
    predicted_label: Label
    correct: bool
    predicted_tier: Text
    score: float | None = None
    completeness: float | None = None
    p_chance: float | None
    crossmatch_decision: Text
    p_id_best: float | None = None
    matched_entry_id: str | None = None
    expected_entry_id: str | None = None
    elapsed_seconds: float


class RobustnessCheck(Record):
    group: Text
    candidate_ids: list[str]
    label_stable: bool
    p_chance_monotonic: bool
    p_id_non_increasing: bool
    score_non_increasing: bool
    detail: Text

    @property
    def passed(self) -> bool:
        return (
            self.label_stable
            and self.p_chance_monotonic
            and self.p_id_non_increasing
            and self.score_non_increasing
        )


class EvaluationReport(Record):
    dataset_id: Text
    rules_version: Text
    synthetic: bool
    total: int
    label_accuracy: float
    baseline_label_accuracy: float
    improvement_pp: float
    counterpart_accuracy: float
    counterpart_sample: int
    insufficient_recall: float
    traceability_rate: float
    provenance_rate: float
    pipeline_success_rate: float
    mean_latency_seconds: float
    max_latency_seconds: float
    metrics: list[Metric]
    confusion: dict[str, dict[str, int]]
    robustness: list[RobustnessCheck]
    cases: list[CaseOutcome]
    notes: list[str]


def _nearest(case_candidate: ScreeningCandidate) -> CounterpartEntry | None:
    if not case_candidate.counterparts:
        return None
    base = EquatorialPosition(
        ra_deg=case_candidate.localization.ra_deg,
        dec_deg=case_candidate.localization.dec_deg,
        frame=case_candidate.localization.frame,
    )
    return min(
        case_candidate.counterparts,
        key=lambda entry: separation_arcsec(
            base,
            EquatorialPosition(
                ra_deg=entry.ra_deg, dec_deg=entry.dec_deg, frame="ICRS"
            ),
        ),
    )


def baseline_label(case: EvaluationCase, service: ScreeningService) -> Label:
    """Nearest-neighbour baseline with simple cuts and no P_chance or rule engine."""
    candidate = case.candidate
    rules = service.rules
    entry = _nearest(candidate)
    if entry is None:
        return "insufficient"
    simbad = entry.simbad
    labels: set[str] = set()
    if simbad is not None:
        if simbad.object_type:
            labels.add(simbad.object_type.strip().casefold())
        labels.update(
            item.strip().casefold() for item in simbad.classifications if item.strip()
        )
    xrb_types = {item.casefold() for item in rules.feature_config.known_xrb_types}
    cv_types = {item.casefold() for item in rules.feature_config.known_cv_types}
    agn_types = {item.casefold() for item in rules.feature_config.agn_types}
    if labels & xrb_types:
        return "XRB-like"
    if labels & cv_types:
        return "CV-like"
    if labels & agn_types:
        return "excluded-AGN"
    if candidate.flare_hit:
        return "excluded-flare"
    if (
        entry.wise is not None
        and entry.wise.w1_mag is not None
        and entry.wise.w2_mag is not None
        and entry.wise.point_source
        and entry.wise.w1_mag - entry.wise.w2_mag > 0.8
    ):
        return "excluded-AGN"
    if (
        entry.lightcurve is not None
        and entry.lightcurve.n_flares is not None
        and entry.lightcurve.n_flares >= 2
        and entry.lamost is not None
        and (entry.lamost.spectype or "").upper().startswith("M")
    ):
        return "excluded-flare"
    hardness = candidate.xray.hardness_ratio
    if hardness is not None:
        if hardness < 1.0:
            return "CV-like"
        return "XRB-like"
    if (
        entry.gaia is not None
        and entry.gaia.bp_rp is not None
        and entry.gaia.bp_rp < 0.8
    ):
        return "CV-like"
    return "insufficient"


def _fraction(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _robustness_checks(
    cases: dict[str, EvaluationCase], dossiers: dict[str, ScreeningDossier]
) -> list[RobustnessCheck]:
    groups: dict[str, list[str]] = defaultdict(list)
    for cid, case in cases.items():
        group = case.evaluation.robustness_group
        if group:
            groups[group].append(cid)
    checks: list[RobustnessCheck] = []
    for group, cids in sorted(groups.items()):
        ordered = sorted(
            cids,
            key=lambda cid: dossiers[cid].candidate.localization.radius_arcsec,
        )
        small, large = (dossiers[ordered[0]], dossiers[ordered[-1]])
        labels = {item.verdict.label for item in (small, large)}
        p_small, p_large = small.crossmatch.p_chance, large.crossmatch.p_chance
        if p_small is not None and p_large is not None:
            p_chance_ok = p_large >= p_small
            p_chance_detail = f"p_chance {p_small:.3f}->{p_large:.3f}"
        else:
            p_chance_ok = p_small is None and p_large is None
            p_chance_detail = f"p_chance {p_small}->{p_large}"
        id_small = small.crossmatch.p_id_best
        id_large = large.crossmatch.p_id_best
        p_id_ok = (
            id_large <= id_small
            if id_small is not None and id_large is not None
            else False
        )
        score_small, score_large = small.verdict.score, large.verdict.score
        score_ok = (
            score_large <= score_small + 1e-9
            if score_small is not None and score_large is not None
            else score_small == score_large
        )
        checks.append(
            RobustnessCheck(
                group=group,
                candidate_ids=ordered,
                label_stable=len(labels) == 1,
                p_chance_monotonic=p_chance_ok,
                p_id_non_increasing=p_id_ok,
                score_non_increasing=score_ok,
                detail=(
                    f"{p_chance_detail}; "
                    f"p_id_best {id_small}->{id_large}; "
                    f"score {score_small}->{score_large}; labels {sorted(labels)}"
                ),
            )
        )
    return checks


def evaluate_dataset(
    repository: ScreeningRepository, service: ScreeningService
) -> EvaluationReport:
    evaluation_cases = repository.evaluation_cases()
    cases = {item.candidate.candidate_id: item for item in evaluation_cases}
    result: ScreeningResult = service.screen()
    dossiers = {dossier.candidate.candidate_id: dossier for dossier in result.dossiers}

    outcomes: list[CaseOutcome] = []
    elapsed: list[float] = []
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for cid, case in cases.items():
        start = time.perf_counter()
        run = service.screen(candidate_ids=[cid])
        seconds = time.perf_counter() - start
        elapsed.append(seconds)
        dossier = run.dossiers[0]
        verdict = dossier.verdict
        expected = case.evaluation.expected_label
        correct = verdict.label == expected
        confusion[expected][verdict.label] += 1
        outcomes.append(
            CaseOutcome(
                candidate_id=cid,
                category=case.evaluation.category,
                expected_label=expected,
                predicted_label=verdict.label,
                correct=correct,
                predicted_tier=verdict.tier,
                score=verdict.score,
                completeness=verdict.completeness,
                p_chance=dossier.crossmatch.p_chance,
                crossmatch_decision=dossier.crossmatch.decision,
                p_id_best=dossier.crossmatch.p_id_best,
                matched_entry_id=verdict.matched_entry_id,
                expected_entry_id=case.evaluation.expected_counterpart_entry_id,
                elapsed_seconds=round(seconds, 4),
            )
        )

    total = len(outcomes)
    label_accuracy = _fraction(sum(item.correct for item in outcomes), total)
    baseline_correct = sum(
        baseline_label(case, service) == case.evaluation.expected_label
        for case in evaluation_cases
    )
    baseline_accuracy = _fraction(baseline_correct, total)
    improvement_pp = round((label_accuracy - baseline_accuracy) * 100.0, 2)

    counterpart_pool = [
        item
        for item in outcomes
        if item.crossmatch_decision == "reliable_unique"
        and item.p_id_best is not None
        and item.p_id_best >= service.rules.crossmatch.p_id_reliable
        and item.expected_entry_id is not None
    ]
    counterpart_correct = sum(
        item.matched_entry_id == item.expected_entry_id for item in counterpart_pool
    )
    counterpart_accuracy = _fraction(counterpart_correct, len(counterpart_pool))

    insufficient_expected = [
        item for item in outcomes if item.expected_label == "insufficient"
    ]
    insufficient_recall = _fraction(
        sum(item.predicted_label == "insufficient" for item in insufficient_expected),
        len(insufficient_expected),
    )

    traceable = 0
    evidence_total = 0
    evidence_with_provenance = 0
    for dossier in dossiers.values():
        evidence = dossier.evidence
        if evidence and all(
            record.source.strip() and record.rationale.strip() for record in evidence
        ):
            traceable += 1
        for record in evidence:
            evidence_total += 1
            if (
                record.source.strip()
                and record.rule_id.strip()
                and (record.retrieved_at is not None or dossier.synthetic)
            ):
                evidence_with_provenance += 1
    traceability_rate = _fraction(traceable, len(dossiers))
    provenance_rate = _fraction(evidence_with_provenance, evidence_total)

    robustness = _robustness_checks(cases, dossiers)
    success_rate = 1.0 if len(dossiers) == total else _fraction(len(dossiers), total)
    mean_latency = round(sum(elapsed) / len(elapsed), 4) if elapsed else 0.0
    max_latency = round(max(elapsed), 4) if elapsed else 0.0

    metrics = [
        Metric(
            name="label_accuracy",
            value=label_accuracy,
            target=0.80,
            passed=label_accuracy >= 0.80,
            definition="Exact label agreement with expert annotation (XRB-like, CV-like, excluded, insufficient).",
        ),
        Metric(
            name="counterpart_accuracy",
            value=counterpart_accuracy,
            target=0.90,
            passed=counterpart_accuracy >= 0.90,
            definition="Among reliable_unique matches with P_id >= 0.9 and a known counterpart, fraction identifying the annotated entry.",
        ),
        Metric(
            name="insufficient_recall",
            value=insufficient_recall,
            target=0.90,
            passed=insufficient_recall >= 0.90,
            definition="Fraction of samples annotated insufficient that receive the insufficient label.",
        ),
        Metric(
            name="traceability_rate",
            value=traceability_rate,
            target=0.99,
            passed=traceability_rate >= 0.99,
            definition="Fraction of dossiers whose verdict has at least one sourced evidence record with a feature value and threshold.",
        ),
        Metric(
            name="provenance_rate",
            value=provenance_rate,
            target=0.99,
            passed=provenance_rate >= 0.99,
            definition="Fraction of evidence records carrying rule_id, non-empty source and either retrieved_at or an explicit synthetic dataset provenance.",
        ),
        Metric(
            name="pipeline_success_rate",
            value=success_rate,
            target=0.95,
            passed=success_rate >= 0.95,
            definition="Fraction of candidates evaluated end-to-end without an exception (fixture mode, in-process pipeline).",
        ),
        Metric(
            name="max_latency_seconds",
            value=max_latency,
            target=60.0,
            passed=max_latency <= 60.0,
            definition="Maximum single-candidate wall time from input to dossier (fixture mode).",
        ),
        Metric(
            name="improvement_over_baseline_pp",
            value=improvement_pp,
            target=10.0,
            passed=improvement_pp >= 10.0,
            definition="Label-accuracy gain in percentage points over the nearest-neighbour baseline without P_chance or rules.",
        ),
    ]

    notes = [
        "Dataset is a synthetic 30-case replay; metrics validate the pipeline logic, not real-sky performance.",
        "Counterpart accuracy only covers cases where the pipeline itself reports a reliable unique match with P_id >= 0.9.",
        "In fixture mode there are no external tool calls; pipeline_success_rate measures deterministic in-process execution.",
        "Robustness checks compare the 12 arcsec and 40 arcsec localization of the same source within each pair.",
    ]
    return EvaluationReport(
        dataset_id=repository.dataset_id,
        rules_version=service.rules.version,
        synthetic=repository.synthetic,
        total=total,
        label_accuracy=label_accuracy,
        baseline_label_accuracy=baseline_accuracy,
        improvement_pp=improvement_pp,
        counterpart_accuracy=counterpart_accuracy,
        counterpart_sample=len(counterpart_pool),
        insufficient_recall=insufficient_recall,
        traceability_rate=traceability_rate,
        provenance_rate=provenance_rate,
        pipeline_success_rate=success_rate,
        mean_latency_seconds=mean_latency,
        max_latency_seconds=max_latency,
        metrics=metrics,
        confusion={key: dict(value) for key, value in sorted(confusion.items())},
        robustness=robustness,
        cases=outcomes,
        notes=notes,
    )
