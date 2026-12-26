"""Deterministic tests for rule loading, three-valued conditions and verdict logic."""

import pytest

from ep_mcp.services.rule_engine import (
    Condition,
    decide,
    eval_condition,
    evaluate_score_rules,
    load_rules,
    score_type,
)


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def xrb_features() -> dict[str, dict[str, object]]:
    return {
        "F00": {
            "p_chance": 0.1,
            "decision": "reliable_unique",
            "has_counterpart": True,
            "has_optical_or_ir": True,
            "optical_limit_mag": 21.5,
            "deep_optical_limit": True,
        },
        "F01": {"ratio": 50.0},
        "F02": {"hardness_ratio": 2.0},
        "F03": {"duration_ks": 3.5, "short_timescale": False},
        "F04": {"bp_rp_dereddened": 1.2},
        "F05": {"distance_kpc": 5.0, "in_disk": True},
        "F06": {"w1_w2": 0.1, "point_source": True},
        "F07": {"ew_ha": 10.0, "ew_he1": 0.0, "ew_he2": 0.0},
        "F08": {"spectype": "K3", "continuum": "late"},
        "F09": {"matched": True, "flux_ratio": 1.0},
        "F10": {"amplitude_mag": 0.2, "outburst_duration_days": 0.0, "n_outbursts": 0},
        "F11": {"known_class": "other", "agn": False, "vsx_known_cv": False},
        "F12": {"ep_flare_hit": False, "m_dwarf": False, "n_flares": 0},
    }


def test_rule_book_structure(rules):
    assert rules.version == "0.2"
    assert len(rules.hard_rules) == 4
    assert len(rules.score_rules) == 16
    ids = [rule.id for rule in rules.score_rules]
    assert len(ids) == len(set(ids))
    assert [rule.weight for rule in rules.score_rules if rule.id == "E01"] == [-25]
    assert [rule.weight for rule in rules.score_rules if rule.id == "X07"] == [5]


def test_three_valued_condition_logic():
    condition = Condition.model_validate(
        {
            "all": [
                {"feature": "F02", "field": "hardness_ratio", "op": ">", "value": 1.0},
                {"feature": "F03", "field": "duration_ks", "op": ">", "value": 1.0},
            ]
        }
    )
    assert (
        eval_condition(
            condition, {"F02": {"hardness_ratio": 2.0}, "F03": {"duration_ks": 3.0}}
        )
        == "true"
    )
    assert (
        eval_condition(
            condition, {"F02": {"hardness_ratio": 0.5}, "F03": {"duration_ks": 3.0}}
        )
        == "false"
    )
    # A missing operand makes the conjunction indeterminate, never silently false.
    assert eval_condition(condition, {"F02": {"hardness_ratio": 0.5}}) == "false"
    assert eval_condition(condition, {"F02": {"hardness_ratio": 2.0}}) == "missing"
    either = Condition.model_validate(
        {
            "any": [
                {"feature": "F07", "field": "ew_he2", "op": ">", "value": 1.0},
                {"feature": "F07", "field": "ew_he1", "op": ">", "value": 1.0},
            ]
        }
    )
    assert eval_condition(either, {"F07": {"ew_he1": 2.0}}) == "true"
    assert eval_condition(either, {"F07": {"ew_he1": 0.5, "ew_he2": 0.2}}) == "false"
    assert eval_condition(either, {"F07": {"ew_he1": 0.5, "ew_he2": 3.0}}) == "true"
    # One operand false, the other unknown: the disjunction cannot be decided.
    assert eval_condition(either, {"F07": {"ew_he1": 0.5}}) == "missing"


def test_condition_validation_rejects_malformed_leaf():
    with pytest.raises(ValueError):
        Condition.model_validate({"feature": "F01", "field": "ratio"})
    with pytest.raises(ValueError):
        Condition.model_validate(
            {"feature": "F01", "field": "ratio", "op": "in", "value": 3}
        )


def test_xrb_scoring_formula(rules):
    features = xrb_features()
    decision = decide(rules, features)
    # X pool = 15+10+15+12+6+10+5 = 73; triggered 15+10+15+12+6+5, X06 false (-10).
    expected_xrb = round(100.0 * (15 + 10 + 15 + 12 + 6 - 10 + 5) / 73.0, 2)
    assert decision.label == "XRB-like"
    assert decision.tier == "high_priority"
    assert decision.score_xrb == pytest.approx(expected_xrb)
    assert decision.score_cv is not None and decision.score_cv < 0
    assert decision.completeness == pytest.approx(1.0)
    assert decision.recommended_action == "follow_up_now"


def test_missing_features_are_excluded_from_denominator(rules):
    features = xrb_features()
    for key in ("F07", "F08"):
        features.pop(key)
    decision = decide(rules, features)
    assert decision.label == "XRB-like"
    # X04 (12) and C01 (18) are removed from their pools instead of scoring as false.
    assert decision.completeness_xrb == pytest.approx((73 - 12) / 73, abs=1e-4)
    assert decision.completeness_cv == pytest.approx((87 - 18) / 87, abs=1e-4)
    missing_features = {record.feature for record in decision.missing}
    assert {"F07", "F08"} <= missing_features


def test_hard_rules_precede_scoring(rules):
    known = xrb_features()
    known["F11"]["known_class"] = "CV"
    verdict = decide(rules, known)
    assert verdict.label == "known-CV"
    assert verdict.tier == "known"
    assert verdict.hard_rule_id == "S1"
    assert verdict.score is None
    assert len(verdict.evidence) == 1 and verdict.evidence[0].rule_id == "S1"

    agn = xrb_features()
    agn["F06"] = {"w1_w2": 1.1, "point_source": True}
    verdict = decide(rules, agn)
    assert verdict.label == "excluded-AGN"
    assert verdict.hard_rule_id == "S2"

    flare = xrb_features()
    flare["F12"] = {"ep_flare_hit": True}
    verdict = decide(rules, flare)
    assert verdict.label == "excluded-flare"
    assert verdict.hard_rule_id == "S3"

    too_uncertain = xrb_features()
    too_uncertain["F00"]["p_chance"] = 0.9
    verdict = decide(rules, too_uncertain)
    assert verdict.label == "insufficient"
    assert verdict.hard_rule_id == "S4"


def test_match_quality_gate_blocks_hard_rules(rules):
    blocked = [
        ("p_chance_too_high", 0.9),
        ("ambiguous", 0.1),
        ("no_counterpart", 0.1),
        ("confidence_undetermined", None),
    ]
    for decision, p_chance in blocked:
        known = xrb_features()
        known["F11"]["known_class"] = "CV"
        known["F00"]["decision"] = decision
        if p_chance is None:
            known["F00"].pop("p_chance")
        else:
            known["F00"]["p_chance"] = p_chance
        verdict = decide(rules, known)
        assert verdict.label == "insufficient", decision
        assert verdict.hard_rule_id != "S1"

        agn = xrb_features()
        agn["F06"] = {"w1_w2": 1.1, "point_source": True}
        agn["F00"]["decision"] = decision
        if p_chance is None:
            agn["F00"].pop("p_chance")
        else:
            agn["F00"]["p_chance"] = p_chance
        verdict = decide(rules, agn)
        assert verdict.label == "insufficient", decision
        assert verdict.hard_rule_id != "S2"

        flare = xrb_features()
        flare["F12"] = {"ep_flare_hit": True}
        flare["F00"]["decision"] = decision
        if p_chance is None:
            flare["F00"].pop("p_chance")
        else:
            flare["F00"]["p_chance"] = p_chance
        verdict = decide(rules, flare)
        assert verdict.label == "insufficient", decision
        assert verdict.hard_rule_id != "S3"


def test_reliable_unique_still_triggers_hard_rules(rules):
    features = xrb_features()
    features["F11"]["known_class"] = "XRB"
    features["F06"] = {"w1_w2": 1.1, "point_source": True}
    verdict = decide(rules, features)
    assert verdict.label == "known-XRB"
    assert verdict.hard_rule_id == "S1"


def test_soft_wedge_needs_a_point_source(rules):
    features = xrb_features()
    features["F06"] = {"w1_w2": 1.1}  # morphology unknown -> S2 is missing, not true
    verdict = decide(rules, features)
    assert verdict.label != "excluded-AGN"


def test_low_completeness_forces_insufficient(rules):
    features = {
        "F00": {
            "p_chance": 0.1,
            "decision": "reliable_unique",
            "has_counterpart": True,
            "has_optical_or_ir": True,
            "optical_limit_mag": 21.5,
            "deep_optical_limit": True,
        },
        "F01": {"ratio": 40.0},
        "F06": {"w1_w2": 0.1, "point_source": True},
    }
    decision = decide(rules, features)
    assert decision.score_xrb is not None and decision.score_xrb > 0
    assert decision.completeness is not None and decision.completeness < 0.4
    assert decision.label == "insufficient"
    assert decision.tier == "insufficient"


def test_type_ambiguity_margin(rules):
    loose = rules.model_copy(
        update={
            "scoring": rules.scoring.model_copy(
                update={"type_ambiguity_margin": 1000.0}
            )
        }
    )
    decision = decide(loose, xrb_features())
    assert decision.label == "ambiguous-type"
    assert decision.tier == "ambiguous"


def test_exclusion_rules_are_evaluated_as_evidence(rules):
    features = xrb_features()
    features["F06"] = {"w1_w2": 1.1, "point_source": True}
    outcomes = {
        outcome.rule.id: outcome for outcome in evaluate_score_rules(rules, features)
    }
    assert outcomes["E01"].truth == "true"
    assert outcomes["E02"].truth == "false"
    xrb = score_type("XRB-like", list(outcomes.values()))
    cv = score_type("CV-like", list(outcomes.values()))
    assert xrb.score is not None and cv.score is not None


def test_undetermined_confidence_forces_insufficient(rules):
    features = xrb_features()
    features["F00"] = {
        "decision": "confidence_undetermined",
        "has_counterpart": False,
        "has_optical_or_ir": False,
    }
    decision = decide(rules, features)
    assert decision.label == "insufficient"
    assert decision.tier == "insufficient"
    assert decision.score is None
    assert decision.recommended_action == "obtain_missing_data"
    assert decision.hard_rule_id is None
    assert any("包含概率未定" in reason for reason in decision.reasons)
