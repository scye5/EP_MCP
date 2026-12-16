"""Analytic checks for the Demo C Bayesian crossmatch."""

import math

import pytest

from ep_mcp.models.screening import (
    CounterpartEntry,
    GaiaMeasurement,
    ScreeningLocalization,
)
from ep_mcp.services.crossmatch import (
    CrossmatchPolicy,
    chance_alignment_probability,
    differential_background_density,
    evaluate_counterparts,
    likelihood_ratio,
    magnitude_prior_pdf,
    sigma_from_containment,
)


def entry(
    entry_id: str,
    ra: float = 10.0,
    dec: float = 0.0,
    *,
    g: float | None = 17.5,
    pos_error: float = 0.0,
) -> CounterpartEntry:
    return CounterpartEntry(
        entry_id=entry_id,
        catalog="Gaia DR3",
        catalog_id=f"ID-{entry_id}",
        ra_deg=ra,
        dec_deg=dec,
        pos_error_arcsec=pos_error,
        gaia=GaiaMeasurement(g_mag=g) if g is not None else None,
    )


def base(
    radius: float = 210.0, confidence: float = 0.90, ra: float = 10.0, dec: float = 0.0
) -> ScreeningLocalization:
    """WXT alert localization; the project convention radius is 210 arcsec."""
    return ScreeningLocalization(
        ra_deg=ra, dec_deg=dec, radius_arcsec=radius, confidence=confidence
    )


def test_sigma_conversion_matches_two_dimensional_gaussian():
    sigma = sigma_from_containment(20.0, 0.90)
    assert sigma == pytest.approx(20.0 / math.sqrt(-2.0 * math.log(0.1)))
    assert sigma == pytest.approx(20.0 / 2.145966, rel=1e-5)
    # 1-D 68.27% factor 1.515 corresponds to sqrt(-2 ln(1 - p)) at p = 0.6827.
    assert 1.515 == pytest.approx(math.sqrt(-2.0 * math.log(1.0 - 0.6827)), abs=2e-3)
    with pytest.raises(ValueError):
        sigma_from_containment(0.0, 0.9)
    with pytest.raises(ValueError):
        sigma_from_containment(10.0, 1.0)


def test_chance_alignment_probability_small_area_limit():
    radius, density = 28.0, 2000.0
    area_deg2 = math.pi * (radius / 3600.0) ** 2
    expected = -math.expm1(-area_deg2 * density)
    assert chance_alignment_probability(radius, density) == pytest.approx(expected)
    assert chance_alignment_probability(1000.0, 1e9) == 1.0
    assert chance_alignment_probability(10.0, 0.0) == 0.0
    with pytest.raises(ValueError):
        chance_alignment_probability(0.0, 100.0)


def test_likelihood_ratio_formula():
    policy = CrossmatchPolicy()
    sigma = 9.32
    mag = 17.5
    density = 2000.0
    lr = likelihood_ratio(1.0, sigma, mag, density, policy)
    q = magnitude_prior_pdf(
        mag, policy.magnitude_prior_mean, policy.magnitude_prior_sigma
    )
    n = differential_background_density(density, policy.magnitude_range)
    expected = q * math.exp(-1.0 / (2 * sigma**2)) / (2 * math.pi * sigma**2 * n)
    assert lr == pytest.approx(expected)
    # Moving further from the X-ray centre lowers the likelihood ratio.
    assert likelihood_ratio(20.0, sigma, mag, density, policy) < lr


def test_reliable_unique_match():
    policy = CrossmatchPolicy()
    outcome = evaluate_counterparts(
        base(),
        [entry("c1", ra=10.0 + 30.0 / 3600.0)],
        5.0,
        policy,
        base_source="WXT",
    )
    summary = outcome.summary
    assert summary.base_source == "WXT"
    assert summary.sigma_ep_arcsec == pytest.approx(210.0 / 2.145966, rel=1e-5)
    assert summary.decision == "reliable_unique"
    assert summary.n_within_radius == 1
    assert summary.p_id_best is not None and summary.p_id_best >= policy.p_id_reliable
    assert 0.0 < summary.p_chance < policy.p_chance_max
    assert outcome.matches[0].entry_id == "c1"
    assert outcome.matches[0].separation_arcsec == pytest.approx(30.0, abs=0.02)
    assert outcome.matches[0].p_id == summary.p_id_best
    assert [match.entry_id for match in outcome.selected] == ["c1"]


def test_wide_error_circle_fails_chance_criterion():
    policy = CrossmatchPolicy()
    outcome = evaluate_counterparts(
        base(radius=180.0),
        [entry("c1", ra=10.0 + 30.0 / 3600.0)],
        200000.0,
        policy,
        base_source="WXT",
    )
    assert outcome.summary.decision == "p_chance_too_high"
    assert outcome.summary.p_chance > policy.p_chance_max
    assert outcome.summary.n_within_radius == 1


def test_no_counterpart():
    outcome = evaluate_counterparts(
        base(), [], 5.0, CrossmatchPolicy(), base_source="WXT"
    )
    assert outcome.summary.decision == "no_counterpart"
    assert outcome.matches == []
    assert outcome.summary.p_id_best is None


def test_multiple_counterparts_are_ambiguous_and_p_id_normalised():
    policy = CrossmatchPolicy()
    entries = [
        entry("c1", ra=10.0 + 30.0 / 3600.0, g=17.0),
        entry("c2", ra=10.0 + 90.0 / 3600.0, g=18.0),
        entry("c3", ra=10.0 + 170.0 / 3600.0, g=19.0),
    ]
    outcome = evaluate_counterparts(base(), entries, 5.0, policy, base_source="WXT")
    summary = outcome.summary
    assert summary.decision == "ambiguous"
    assert summary.n_within_radius == 3
    assert len(outcome.matches) == 3
    assert len(outcome.selected) == 3
    p_ids = [match.p_id for match in outcome.matches]
    assert all(value is not None and value < policy.p_id_reliable for value in p_ids)
    lrs = [match.likelihood_ratio for match in outcome.matches]
    assert all(value is not None for value in lrs)
    total = sum(value for value in lrs if value is not None)
    assert sum(value for value in p_ids if value is not None) == pytest.approx(
        total / (1.0 + total)
    )
    # Matches are ranked by P_id: separation and magnitude prior both matter.
    assert p_ids == sorted(p_ids, reverse=True)
    assert outcome.matches[0].entry_id == summary.entry_id_best == "c1"


def test_counterpart_without_magnitude_has_no_p_id():
    outcome = evaluate_counterparts(
        base(), [entry("c1", g=None)], 5.0, CrossmatchPolicy(), base_source="WXT"
    )
    assert outcome.summary.decision == "ambiguous"
    assert outcome.matches[0].likelihood_ratio is None
    assert outcome.matches[0].p_id is None


def test_undetermined_confidence_skips_matching():
    loc = ScreeningLocalization(
        ra_deg=10.0, dec_deg=0.0, radius_arcsec=156.0, confidence=None
    )
    outcome = evaluate_counterparts(
        loc, [entry("c1")], 5.0, CrossmatchPolicy(), base_source="WXT"
    )
    summary = outcome.summary
    assert summary.decision == "confidence_undetermined"
    assert summary.base_localization.confidence is None
    assert summary.sigma_ep_arcsec is None
    assert summary.match_radius_arcsec is None
    assert summary.p_chance is None
    assert summary.p_id_best is None
    assert summary.n_within_radius == 0
    assert outcome.matches == []
    assert outcome.selected == []
    assert any("undetermined" in item for item in summary.assumptions)
    with pytest.raises(ValueError):
        ScreeningLocalization(
            ra_deg=10.0, dec_deg=0.0, radius_arcsec=156.0, confidence=1.5
        )
