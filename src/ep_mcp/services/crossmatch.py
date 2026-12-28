"""Uncertainty-aware Bayesian counterpart matching for Demo C (section 6)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field, model_validator

from ep_mcp.models import Positive, Probability, Record
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.screening import (
    CounterpartEntry,
    CounterpartMatch,
    CrossmatchDecision,
    CrossmatchSummary,
    ScreeningLocalization,
)
from ep_mcp.services.coordinates import separation_arcsec

TWO_PI = 2.0 * math.pi


class CrossmatchPolicy(Record):
    """Bayesian crossmatch configuration; values live in demo_c_rules.yaml."""

    sigma_sys_arcsec: Positive = 0.2
    k_match: Positive = 3.0
    p_chance_max: Probability = 0.5
    p_id_reliable: Probability = 0.9
    magnitude_prior_mean: float = 19.5
    magnitude_prior_sigma: Positive = 2.5
    magnitude_range: Positive = 10.0
    max_ambiguous_counterparts: int = Field(default=3, ge=1, le=10)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.k_match < 1:
            raise ValueError("k_match must be at least one sigma")
        return self


def sigma_from_containment(radius_arcsec: float, confidence: float) -> float:
    """Convert a circular-Gaussian containment radius to its 1-sigma width.

    For a 2-D circular Gaussian P(< r) = 1 - exp(-r^2 / (2 sigma^2)), hence
    sigma = r / sqrt(-2 ln(1 - confidence)). At confidence 0.90 this is r / 2.146.
    The Demo C plan draft used r90 / 1.515, which is the 68.3% (1-D) factor; the
    implementation uses the general containment formula and documents the difference.
    """
    if not math.isfinite(radius_arcsec) or radius_arcsec <= 0:
        raise ValueError("containment radius must be positive and finite")
    if not 0 < confidence < 1:
        raise ValueError("containment probability must lie strictly between 0 and 1")
    return radius_arcsec / math.sqrt(-2.0 * math.log1p(-confidence))


def chance_alignment_probability(
    match_radius_arcsec: float, density_per_deg2: float
) -> float:
    """P_chance = 1 - exp(-pi r^2 n) for a circular search area in degrees."""
    if match_radius_arcsec <= 0 or density_per_deg2 < 0:
        raise ValueError("match radius must be positive and density non-negative")
    area_deg2 = math.pi * (match_radius_arcsec / 3600.0) ** 2
    exponent = area_deg2 * density_per_deg2
    if exponent > 700:
        return 1.0
    return max(0.0, min(1.0, -math.expm1(-exponent)))


def magnitude_prior_pdf(mag: float, mean: float, sigma: float) -> float:
    """Normalised Gaussian magnitude prior q(m) (per magnitude)."""
    if sigma <= 0:
        raise ValueError("prior sigma must be positive")
    z = (mag - mean) / sigma
    if z * z > 1400:
        return 0.0
    return math.exp(-0.5 * z * z) / (math.sqrt(TWO_PI) * sigma)


def differential_background_density(
    density_per_deg2: float, magnitude_range: float
) -> float:
    """Background surface density n(m) in sources per magnitude per arcsec^2."""
    if magnitude_range <= 0:
        raise ValueError("magnitude range must be positive")
    return density_per_deg2 / (magnitude_range * 3600.0 * 3600.0)


def likelihood_ratio(
    separation_arcsec: float,
    sigma_total_arcsec: float,
    magnitude: float,
    density_per_deg2: float,
    policy: CrossmatchPolicy,
) -> float:
    """LR = [q(m) / (2 pi sigma^2)] exp(-d^2 / 2 sigma^2) / n(m)."""
    if sigma_total_arcsec <= 0 or density_per_deg2 <= 0:
        return 0.0
    q = magnitude_prior_pdf(
        magnitude, policy.magnitude_prior_mean, policy.magnitude_prior_sigma
    )
    n = differential_background_density(density_per_deg2, policy.magnitude_range)
    exponent = -(separation_arcsec * separation_arcsec) / (
        2.0 * sigma_total_arcsec * sigma_total_arcsec
    )
    if exponent < -700:
        return 0.0
    return q * math.exp(exponent) / (TWO_PI * sigma_total_arcsec**2 * n)


@dataclass(frozen=True)
class CrossmatchOutcome:
    summary: CrossmatchSummary
    matches: list[CounterpartMatch]
    selected: list[CounterpartMatch]


ASSUMPTIONS = (
    "Independent circular Gaussian positional errors; EP radius converted to 1-sigma by "
    "sigma = r / sqrt(-2 ln(1 - confidence)), i.e. r90 / 2.146.",
    "sigma_tot combines EP statistical error, catalogue positional error and a fixed 0.2 arcsec systematics term.",
    "The local background density n(<= m_lim) is an input measured in a 0.25 deg^2 field; "
    "n(m) is approximated as uniform per magnitude over the stated magnitude range.",
    "The counterpart magnitude prior q(m) is a Gaussian per magnitude; P_id is normalised over "
    "all counterparts inside the match radius, P_id = LR / (1 + sum LR).",
    "Positions and radii come from the WXT alert or source record only; the containment "
    "probability must be stated by that record and is never assumed. FXT follow-up "
    "positions are not used as the matching base.",
)

CONFIDENCE_UNDETERMINED_NOTE = (
    "Localization confidence is undetermined (null): sigma_ep, P_chance and P_id are not "
    "computed and no counterpart is matched until the containment probability is supplied."
)


def evaluate_counterparts(
    base: ScreeningLocalization,
    entries: Sequence[CounterpartEntry],
    density_per_deg2: float | None,
    policy: CrossmatchPolicy,
    *,
    base_source: Literal["WXT"],
) -> CrossmatchOutcome:
    """Evaluate matches of every counterpart against the base localization."""
    confidence = base.confidence
    if confidence is None:
        # An undetermined containment probability blocks the sigma conversion, so
        # no probabilistic matching is attempted; the record stays explicit.
        summary = CrossmatchSummary(
            base_source=base_source,
            base_localization=base,
            sigma_sys_arcsec=policy.sigma_sys_arcsec,
            local_density_per_deg2=density_per_deg2,
            n_within_radius=0,
            decision="confidence_undetermined",
            assumptions=[*ASSUMPTIONS, CONFIDENCE_UNDETERMINED_NOTE],
        )
        return CrossmatchOutcome(summary=summary, matches=[], selected=[])

    if density_per_deg2 is None:
        summary = CrossmatchSummary(
            base_source=base_source,
            base_localization=base,
            sigma_sys_arcsec=policy.sigma_sys_arcsec,
            sigma_ep_arcsec=sigma_from_containment(base.radius_arcsec, confidence),
            n_within_radius=None,
            decision="density_unavailable",
            assumptions=[*ASSUMPTIONS, "No selection-matched local source density was supplied."],
        )
        return CrossmatchOutcome(summary=summary, matches=[], selected=[])
    base_position = EquatorialPosition(
        ra_deg=base.ra_deg, dec_deg=base.dec_deg, frame=base.frame
    )
    sigma_ep = sigma_from_containment(base.radius_arcsec, confidence)
    sigma_base = math.hypot(sigma_ep, policy.sigma_sys_arcsec)
    radius_base = policy.k_match * sigma_base
    p_chance_base = chance_alignment_probability(radius_base, density_per_deg2)

    provisional: list[CounterpartMatch] = []
    for entry in entries:
        if entry.pos_error_arcsec is None:
            continue
        sigma_total = math.sqrt(
            sigma_ep**2 + entry.pos_error_arcsec**2 + policy.sigma_sys_arcsec**2
        )
        radius = policy.k_match * sigma_total
        separation = separation_arcsec(
            base_position,
            EquatorialPosition(
                ra_deg=entry.ra_deg, dec_deg=entry.dec_deg, frame="ICRS"
            ),
        )
        if separation > radius:
            continue
        p_chance = chance_alignment_probability(radius, density_per_deg2)
        magnitude = entry.gaia.g_mag if entry.gaia is not None else None
        lr = (
            likelihood_ratio(
                separation, sigma_total, magnitude, density_per_deg2, policy
            )
            if magnitude is not None
            else None
        )
        provisional.append(
            CounterpartMatch(
                entry_id=entry.entry_id,
                catalog=entry.catalog,
                catalog_id=entry.catalog_id,
                separation_arcsec=separation,
                sigma_cat_arcsec=entry.pos_error_arcsec,
                sigma_total_arcsec=sigma_total,
                match_radius_arcsec=radius,
                p_chance=p_chance,
                magnitude=magnitude,
                likelihood_ratio=lr,
                p_id=None,
            )
        )

    total_lr = sum(
        match.likelihood_ratio
        for match in provisional
        if match.likelihood_ratio is not None
    )
    if total_lr > 0:
        provisional = [
            match.model_copy(
                update={
                    "p_id": (match.likelihood_ratio / (1.0 + total_lr))
                    if match.likelihood_ratio is not None
                    else 0.0
                }
            )
            for match in provisional
        ]

    provisional.sort(
        key=lambda match: (
            match.p_id is None,
            -(match.p_id or 0.0),
            -(match.likelihood_ratio or 0.0),
            match.separation_arcsec,
            match.entry_id,
        )
    )

    decision: CrossmatchDecision
    selected: list[CounterpartMatch]
    if not provisional:
        decision, selected = "no_counterpart", []
    elif p_chance_base > policy.p_chance_max:
        decision, selected = "p_chance_too_high", provisional[:1]
    else:
        best = provisional[0]
        n_competitors = len(provisional) - 1
        if (
            best.p_id is not None
            and best.p_id >= policy.p_id_reliable
            and n_competitors <= 1
        ):
            decision, selected = "reliable_unique", provisional[:1]
        else:
            decision = "ambiguous"
            selected = provisional[: policy.max_ambiguous_counterparts]

    summary = CrossmatchSummary(
        base_source=base_source,
        base_localization=base,
        sigma_ep_arcsec=sigma_ep,
        sigma_sys_arcsec=policy.sigma_sys_arcsec,
        match_radius_arcsec=radius_base,
        local_density_per_deg2=density_per_deg2,
        p_chance=p_chance_base,
        n_within_radius=len(provisional),
        decision=decision,
        p_id_best=provisional[0].p_id if provisional else None,
        entry_id_best=provisional[0].entry_id if provisional else None,
        assumptions=list(ASSUMPTIONS),
    )
    return CrossmatchOutcome(summary=summary, matches=provisional, selected=selected)
