"""Interpretable rule engine for Demo C (hard rules first, then weighted scoring)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Literal, Self, cast

import yaml  # type: ignore[import-untyped]
from pydantic import Field, JsonValue, model_validator

from ep_mcp.models import Positive, Probability, Record, Text
from ep_mcp.models.screening import (
    EvidenceRecord,
    Label,
    MissingRecord,
    RecommendedAction,
    Tier,
)
from ep_mcp.services.crossmatch import CrossmatchPolicy

Operator = Literal[">", ">=", "<", "<=", "==", "!=", "in", "not_in"]
Truth = Literal["true", "false", "missing"]
ScoreLabel = Literal["XRB-like", "CV-like", "shared", "exclusion"]
FeatureMap = dict[str, dict[str, JsonValue]]


class Condition(Record):
    """A declarative comparison, or an all/any combination of conditions."""

    feature: str | None = None
    field: str | None = None
    op: Operator | None = None
    value: JsonValue | None = None
    all: list[Condition] = Field(default_factory=list)
    any: list[Condition] = Field(default_factory=list)

    @model_validator(mode="after")
    def exactly_one_form(self) -> Self:
        leaf = any(
            item is not None for item in (self.feature, self.field, self.op, self.value)
        )
        branches = int(bool(self.all)) + int(bool(self.any))
        if leaf and branches:
            raise ValueError("condition mixes a leaf comparison and a branch")
        if not leaf and branches != 1:
            raise ValueError("condition must be a leaf, all, or any")
        if leaf and not (
            self.feature is not None and self.field is not None and self.op is not None
        ):
            raise ValueError("leaf condition requires feature, field and op")
        if leaf and self.op in ("in", "not_in") and not isinstance(self.value, list):
            raise ValueError("in/not_in condition requires a list value")
        return self


Condition.model_rebuild()


class FeatureMeta(Record):
    name: Text
    unit: str | None = None


class FeatureConfig(Record):
    optical_zero_flux_erg_cm2_s: Positive
    a_g_per_ebv: Positive
    a_bprp_per_ebv: Positive
    color_disabled_ebv: Positive
    parallax_snr_min: Positive
    deep_optical_limit_mag: float
    disk_half_thickness_kpc: Positive
    m_dwarf_spectral_prefixes: list[str]
    m_dwarf_simbad_types: list[str]
    known_xrb_types: list[str]
    known_cv_types: list[str]
    agn_types: list[str]
    vsx_cv_types: list[str]


class ScoringPolicy(Record):
    score_high: float = 70.0
    score_candidate: float = 50.0
    completeness_full: Probability = 0.6
    completeness_min: Probability = 0.4
    type_ambiguity_margin: float = 15.0
    weight_score: float = 0.5
    weight_completeness: float = 0.3
    weight_science: float = 0.2


class HardRule(Record):
    id: Text
    name: Text
    condition: Condition
    label: Literal["known", "excluded-AGN", "excluded-flare", "insufficient"]
    rationale: Text
    source: Text
    label_prefix: str | None = None
    requires_match_decision: str | None = None


class ScoreRule(Record):
    id: Text
    label: ScoreLabel
    weight: float
    condition: Condition
    rationale: Text
    caveat: Text
    source: Text


class DemoCRules(Record):
    version: Text
    methodology: Literal["demo-c-v1"] = "demo-c-v1"
    features: dict[str, FeatureMeta]
    feature_config: FeatureConfig
    crossmatch: CrossmatchPolicy
    scoring: ScoringPolicy
    hard_rules: list[HardRule]
    score_rules: list[ScoreRule]

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        ids = [rule.id for rule in self.hard_rules] + [
            rule.id for rule in self.score_rules
        ]
        if len(ids) != len(set(ids)):
            raise ValueError("rule IDs must be unique")
        known = set(self.features)
        all_rules: list[HardRule | ScoreRule] = [*self.hard_rules, *self.score_rules]
        for rule in all_rules:
            for ref in referenced_fields(rule.condition):
                if ref.feature not in known:
                    raise ValueError(
                        f"{rule.id} references unknown feature {ref.feature}"
                    )
        return self


def load_rules(path: Path | None = None) -> DemoCRules:
    if path is None:
        resource = files("ep_mcp.services").joinpath("data/demo_c_rules.yaml")
        text = resource.read_text(encoding="utf-8")
    else:
        text = path.read_text(encoding="utf-8")
    payload = cast(object, yaml.safe_load(text))
    return DemoCRules.model_validate(payload)


@dataclass(frozen=True)
class FieldRef:
    feature: str
    field: str

    @property
    def key(self) -> str:
        return f"{self.feature}.{self.field}"


def referenced_fields(condition: Condition) -> list[FieldRef]:
    seen: dict[str, FieldRef] = {}
    if condition.all or condition.any:
        children = condition.all or condition.any
        for child in children:
            for ref in referenced_fields(child):
                seen[ref.key] = ref
    else:
        assert condition.feature is not None and condition.field is not None
        ref = FieldRef(feature=condition.feature, field=condition.field)
        seen[ref.key] = ref
    return list(seen.values())


def _has(feature_map: Mapping[str, Mapping[str, JsonValue]], ref: FieldRef) -> bool:
    feature = feature_map.get(ref.feature)
    return (
        feature is not None and ref.field in feature and feature[ref.field] is not None
    )


def _compare(op: Operator, actual: JsonValue, expected: JsonValue | None) -> bool:
    if op in ("in", "not_in"):
        if not isinstance(expected, list):
            raise ValueError("in/not_in requires a list")
        contained = any(actual == item for item in expected)
        return contained if op == "in" else not contained
    if op == "==":
        return bool(actual == expected)
    if op == "!=":
        return bool(actual != expected)
    if isinstance(actual, bool) or isinstance(expected, bool):
        return False
    if not isinstance(actual, (int, float)) or not isinstance(expected, (int, float)):
        return False
    if op == ">":
        return actual > expected
    if op == ">=":
        return actual >= expected
    if op == "<":
        return actual < expected
    return actual <= expected


def eval_condition(condition: Condition, features: FeatureMap) -> Truth:
    if condition.all:
        saw_missing = False
        for child in condition.all:
            result = eval_condition(child, features)
            if result == "false":
                return "false"
            if result == "missing":
                saw_missing = True
        return "missing" if saw_missing else "true"
    if condition.any:
        saw_missing = False
        for child in condition.any:
            result = eval_condition(child, features)
            if result == "true":
                return "true"
            if result == "missing":
                saw_missing = True
        return "missing" if saw_missing else "false"
    assert (
        condition.feature is not None
        and condition.field is not None
        and condition.op is not None
    )
    ref = FieldRef(condition.feature, condition.field)
    if not _has(features, ref):
        return "missing"
    actual = features[ref.feature][ref.field]
    return "true" if _compare(condition.op, actual, condition.value) else "false"


def _render_value(value: JsonValue | None) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def describe_condition(condition: Condition) -> str:
    if condition.all:
        return " AND ".join(
            f"({describe_condition(child)})"
            if (child.all or child.any)
            else describe_condition(child)
            for child in condition.all
        )
    if condition.any:
        return " OR ".join(
            f"({describe_condition(child)})"
            if (child.all or child.any)
            else describe_condition(child)
            for child in condition.any
        )
    assert (
        condition.feature is not None
        and condition.field is not None
        and condition.op is not None
    )
    return f"{condition.feature}.{condition.field} {condition.op} {_render_value(condition.value)}"


def referenced_values(
    condition: Condition, features: FeatureMap
) -> dict[str, JsonValue]:
    values: dict[str, JsonValue] = {}
    for ref in referenced_fields(condition):
        if _has(features, ref):
            values[ref.key] = features[ref.feature][ref.field]
    return values


def missing_fields(condition: Condition, features: FeatureMap) -> list[FieldRef]:
    return [ref for ref in referenced_fields(condition) if not _has(features, ref)]


@dataclass(frozen=True)
class EvaluatedRule:
    rule: ScoreRule
    truth: Truth


@dataclass(frozen=True)
class TypeScore:
    score: float | None
    completeness: float
    available_weight: float
    total_weight: float


@dataclass(frozen=True)
class RuleDecision:
    label: Label
    tier: Tier
    score: float | None
    completeness: float | None
    score_xrb: float | None
    score_cv: float | None
    completeness_xrb: float | None
    completeness_cv: float | None
    counterpart_ambiguous: bool
    recommended_action: RecommendedAction
    reasons: list[str]
    hard_rule_id: str | None
    evidence: list[EvidenceRecord]
    missing: list[MissingRecord]


def evaluate_score_rules(
    rules: DemoCRules, features: FeatureMap
) -> list[EvaluatedRule]:
    return [
        EvaluatedRule(rule=rule, truth=eval_condition(rule.condition, features))
        for rule in rules.score_rules
    ]


def score_type(
    label: Literal["XRB-like", "CV-like"],
    outcomes: Sequence[EvaluatedRule],
) -> TypeScore:
    pool = [
        outcome
        for outcome in outcomes
        if outcome.rule.label == label or outcome.rule.label == "shared"
    ]
    total_weight = sum(abs(outcome.rule.weight) for outcome in pool)
    available = [outcome for outcome in pool if outcome.truth != "missing"]
    available_weight = sum(abs(outcome.rule.weight) for outcome in available)
    if available_weight <= 0 or total_weight <= 0:
        return TypeScore(None, 0.0, 0.0, total_weight)
    numerator = sum(
        outcome.rule.weight * (1.0 if outcome.truth == "true" else -1.0)
        for outcome in available
    )
    return TypeScore(
        score=round(100.0 * numerator / available_weight, 2),
        completeness=round(available_weight / total_weight, 4),
        available_weight=available_weight,
        total_weight=total_weight,
    )


def _feature_label(rules: DemoCRules, feature: str) -> str:
    meta = rules.features.get(feature)
    return meta.name if meta is not None else feature


def _evidence_from_condition(
    rules: DemoCRules,
    *,
    rule_id: str,
    rule_label: ScoreLabel | None,
    condition: Condition,
    features: FeatureMap,
    verdict: Literal["+", "-"],
    weight: float,
    rationale: str,
    source: str,
) -> EvidenceRecord:
    refs = referenced_fields(condition)
    values = referenced_values(condition, features)
    primary = refs[0] if refs else FieldRef("F00", "context")
    features_in_rule = list(dict.fromkeys(ref.feature for ref in refs))
    feature_key = "+".join(features_in_rule) if features_in_rule else primary.feature
    feature_name = " + ".join(
        _feature_label(rules, feature) for feature in features_in_rule
    )
    if len(values) == 1:
        value: JsonValue = next(iter(values.values()))
    else:
        value = cast(JsonValue, values)
    units = {
        rules.features[ref.feature].unit
        for ref in refs
        if ref.feature in rules.features
    }
    unit = next(iter(units)) if len(units) == 1 else None
    return EvidenceRecord(
        rule_id=rule_id,
        feature=feature_key,
        feature_name=feature_name or feature_key,
        value=value,
        unit=unit,
        threshold=describe_condition(condition),
        verdict=verdict,
        weight=weight,
        rationale=rationale,
        source=source,
    )


def _missing_records(
    rules: DemoCRules,
    outcomes: Sequence[EvaluatedRule],
    features: FeatureMap,
) -> list[MissingRecord]:
    features_missing: dict[str, dict[str, object]] = {}
    for outcome in outcomes:
        if outcome.truth != "missing":
            continue
        for ref in missing_fields(outcome.rule.condition, features):
            bucket = features_missing.setdefault(
                ref.feature, {"fields": [], "rules": []}
            )
            fields_list = cast(list[str], bucket["fields"])
            rules_list = cast(list[str], bucket["rules"])
            if ref.field not in fields_list:
                fields_list.append(ref.field)
            if outcome.rule.id not in rules_list:
                rules_list.append(outcome.rule.id)
    records = []
    for feature in sorted(features_missing):
        bucket = features_missing[feature]
        fields_list = cast(list[str], bucket["fields"])
        rules_list = cast(list[str], bucket["rules"])
        records.append(
            MissingRecord(
                feature=feature,
                feature_name=_feature_label(rules, feature),
                fields=fields_list,
                rules=rules_list,
                detail=(
                    f"Missing {', '.join(fields_list)} for {feature}; "
                    f"rules {', '.join(rules_list)} excluded from the denominator. "
                    "No value was inferred or filled by default."
                ),
            )
        )
    return records


def _evidence_for_score_rules(
    rules: DemoCRules,
    outcomes: Sequence[EvaluatedRule],
    features: FeatureMap,
) -> list[EvidenceRecord]:
    records: list[EvidenceRecord] = []
    for outcome in outcomes:
        if outcome.truth == "missing":
            continue
        rule = outcome.rule
        if rule.label == "exclusion":
            if outcome.truth != "true":
                continue
            records.append(
                _evidence_from_condition(
                    rules,
                    rule_id=rule.id,
                    rule_label=rule.label,
                    condition=rule.condition,
                    features=features,
                    verdict="-",
                    weight=rule.weight,
                    rationale=rule.rationale,
                    source=rule.source,
                )
            )
            continue
        records.append(
            _evidence_from_condition(
                rules,
                rule_id=rule.id,
                rule_label=rule.label,
                condition=rule.condition,
                features=features,
                verdict="+" if outcome.truth == "true" else "-",
                weight=rule.weight,
                rationale=rule.rationale,
                source=rule.source,
            )
        )
    return records


def _hard_labels(
    rules: DemoCRules, label: str, features: FeatureMap
) -> tuple[Label, Tier, RecommendedAction]:
    if label == "known":
        known = features.get("F11", {}).get("known_class")
        subtype = "CV" if known == "CV" else "XRB"
        return cast(Label, f"known-{subtype}"), "known", "review_known_source"
    if label == "excluded-AGN":
        return "excluded-AGN", "excluded", "exclude"
    if label == "excluded-flare":
        return "excluded-flare", "excluded", "exclude"
    return "insufficient", "insufficient", "obtain_missing_data"


def decide(rules: DemoCRules, features: FeatureMap) -> RuleDecision:
    """Apply hard rules in order, then score remaining candidates."""
    counter_ambiguous = features.get("F00", {}).get("decision") == "ambiguous"

    crossmatch_decision = features.get("F00", {}).get("decision")
    for hard in rules.hard_rules:
        if (
            hard.requires_match_decision is not None
            and crossmatch_decision != hard.requires_match_decision
        ):
            continue
        truth = eval_condition(hard.condition, features)
        if truth != "true":
            continue
        label, hard_tier, hard_action = _hard_labels(rules, hard.label, features)
        evidence = [
            _evidence_from_condition(
                rules,
                rule_id=hard.id,
                rule_label=None,
                condition=hard.condition,
                features=features,
                verdict="+",
                weight=0.0,
                rationale=hard.rationale,
                source=hard.source,
            )
        ]
        if hard.label == "known":
            prefix = hard.label_prefix or "known-"
            known = features.get("F11", {}).get("known_class")
            assert known in ("XRB", "CV")
            label = cast(Label, f"{prefix}{known}")
        values = referenced_values(hard.condition, features)
        summary = ", ".join(
            f"{key}={_render_value(value)}" for key, value in values.items()
        )
        return RuleDecision(
            label=label,
            tier=hard_tier,
            score=None,
            completeness=None,
            score_xrb=None,
            score_cv=None,
            completeness_xrb=None,
            completeness_cv=None,
            counterpart_ambiguous=counter_ambiguous,
            recommended_action=hard_action,
            reasons=[f"硬规则 {hard.id} {hard.name}: {hard.rationale} ({summary})"],
            hard_rule_id=hard.id,
            evidence=evidence,
            missing=[],
        )

    outcomes = evaluate_score_rules(rules, features)
    xrb = score_type("XRB-like", outcomes)
    cv = score_type("CV-like", outcomes)
    evidence = _evidence_for_score_rules(rules, outcomes, features)
    missing = _missing_records(rules, outcomes, features)
    policy = rules.scoring

    if crossmatch_decision == "confidence_undetermined":
        return RuleDecision(
            label="insufficient",
            tier="insufficient",
            score=None,
            completeness=None,
            score_xrb=None,
            score_cv=None,
            completeness_xrb=xrb.completeness,
            completeness_cv=cv.completeness,
            counterpart_ambiguous=counter_ambiguous,
            recommended_action="obtain_missing_data",
            reasons=[
                "定位包含概率未定（confidence=null）：无法换算 1σ 与 P_chance，"
                "未评估对应体匹配，强制标记为信息不足。"
            ],
            hard_rule_id=None,
            evidence=evidence,
            missing=missing,
        )

    if crossmatch_decision != "reliable_unique":
        # Match-quality gate: only reliable_unique can trigger S1-S3 or enter scoring.
        # S4 already returned above when its condition (p_chance > 0.5 / no counterpart
        # without a deep limit) holds; this catches ambiguous and deep-limit no-counterpart.
        return RuleDecision(
            label="insufficient",
            tier="insufficient",
            score=None,
            completeness=None,
            score_xrb=None,
            score_cv=None,
            completeness_xrb=xrb.completeness,
            completeness_cv=cv.completeness,
            counterpart_ambiguous=counter_ambiguous,
            recommended_action="obtain_missing_data",
            reasons=[
                f"对应体匹配判定为 {crossmatch_decision}，未达到 reliable_unique："
                "不触发硬规则 S1-S3，也不进入计分规则，强制标记为信息不足。"
            ],
            hard_rule_id=None,
            evidence=evidence,
            missing=missing,
        )

    if xrb.score is None and cv.score is None:
        return RuleDecision(
            label="insufficient",
            tier="insufficient",
            score=None,
            completeness=None,
            score_xrb=None,
            score_cv=None,
            completeness_xrb=xrb.completeness,
            completeness_cv=cv.completeness,
            counterpart_ambiguous=counter_ambiguous,
            recommended_action="obtain_missing_data",
            reasons=["无任何规则可用的证据特征，强制标记为信息不足。"],
            hard_rule_id=None,
            evidence=evidence,
            missing=missing,
        )

    if xrb.score is not None and (cv.score is None or xrb.score >= cv.score):
        winner = "XRB-like"
    else:
        winner = "CV-like"
    win: TypeScore = cv if winner == "CV-like" else xrb
    margin = (
        abs(xrb.score - cv.score)
        if xrb.score is not None and cv.score is not None
        else None
    )
    reasons: list[str] = []

    if (win.completeness or 0.0) < policy.completeness_min:
        reasons.append(
            f"信息完整度 {win.completeness:.2f} 低于 {policy.completeness_min:.2f}，强制标记为信息不足。"
        )
        return RuleDecision(
            label="insufficient",
            tier="insufficient",
            score=win.score,
            completeness=win.completeness,
            score_xrb=xrb.score,
            score_cv=cv.score,
            completeness_xrb=xrb.completeness,
            completeness_cv=cv.completeness,
            counterpart_ambiguous=counter_ambiguous,
            recommended_action="obtain_missing_data",
            reasons=reasons,
            hard_rule_id=None,
            evidence=evidence,
            missing=missing,
        )
    assert win.score is not None
    if win.score < policy.score_candidate:
        reasons.append(
            f"最高类别得分 {win.score:.1f} 低于阈值 {policy.score_candidate:.1f}，标记为信息不足。"
        )
        return RuleDecision(
            label="insufficient",
            tier="insufficient",
            score=win.score,
            completeness=win.completeness,
            score_xrb=xrb.score,
            score_cv=cv.score,
            completeness_xrb=xrb.completeness,
            completeness_cv=cv.completeness,
            counterpart_ambiguous=counter_ambiguous,
            recommended_action="obtain_missing_data"
            if missing
            else "wait_for_more_data",
            reasons=reasons,
            hard_rule_id=None,
            evidence=evidence,
            missing=missing,
        )

    if margin is not None and margin < policy.type_ambiguity_margin:
        reasons.append(
            f"Score_XRB={xrb.score:.1f} 与 Score_CV={cv.score:.1f} 差值 {margin:.1f} < "
            f"{policy.type_ambiguity_margin:.1f}，标记为类型待定 (ambiguous-type)。"
        )
        return RuleDecision(
            label="ambiguous-type",
            tier="ambiguous",
            score=win.score,
            completeness=win.completeness,
            score_xrb=xrb.score,
            score_cv=cv.score,
            completeness_xrb=xrb.completeness,
            completeness_cv=cv.completeness,
            counterpart_ambiguous=counter_ambiguous,
            recommended_action="obtain_missing_data"
            if missing
            else "wait_for_more_data",
            reasons=reasons,
            hard_rule_id=None,
            evidence=evidence,
            missing=missing,
        )

    label = cast(Label, winner)
    if win.score >= policy.score_high and win.completeness >= policy.completeness_full:
        tier: Tier = "high_priority"
        action: RecommendedAction = "follow_up_now"
    elif (
        win.score >= policy.score_candidate
        and win.completeness >= policy.completeness_full
    ):
        tier = "candidate"
        action = "wait_for_more_data"
    else:
        tier = "evidence_limited"
        action = "obtain_missing_data"
    if counter_ambiguous and tier == "high_priority":
        tier = "candidate"
        action = "wait_for_more_data"
        reasons.append(
            "对应体匹配存在多候选或无可靠唯一对应体 (ambiguous)，标签降级为候选。"
        )
    reasons.insert(
        0,
        f"{winner}: Score={win.score:.1f}, Completeness={win.completeness:.2f}"
        + (f", margin={margin:.1f}" if margin is not None else ""),
    )
    return RuleDecision(
        label=label,
        tier=tier,
        score=win.score,
        completeness=win.completeness,
        score_xrb=xrb.score,
        score_cv=cv.score,
        completeness_xrb=xrb.completeness,
        completeness_cv=cv.completeness,
        counterpart_ambiguous=counter_ambiguous,
        recommended_action=action,
        reasons=reasons,
        hard_rule_id=None,
        evidence=evidence,
        missing=missing,
    )
