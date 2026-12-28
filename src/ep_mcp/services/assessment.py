"""Evidence-scoped scientific assessment of a processed EP detection."""

import math
from typing import Literal, Self

from astropy import units as u  # type: ignore[import-untyped]
from astropy.cosmology import Planck18  # type: ignore[import-untyped]
from astropy.time import Time  # type: ignore[import-untyped]
from pydantic import Field, model_validator

from ep_mcp.models.remote_archive import ArchiveEvidence
from ep_mcp.models.tdic import TDICEvidence
from ep_mcp.models import (
    EnergyBand,
    Epoch,
    Positive,
    Probability,
    Provenance,
    Record,
    Text,
    canonical_record_json,
)
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    EventRecord,
    NativeQuantity,
    XRayMeasurement,
)
from ep_mcp.models.observation import Nonnegative, Observation
from ep_mcp.services.association import Association, AssociationResult
from ep_mcp.services.infrared import InfraredAssessment, InfraredMatch, associate_infrared
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.history import (
    CounterpartHistory,
    HistoricalInvestigation,
    band_flux,
)

Status = Literal["supported", "plausible", "disfavored", "insufficient_evidence"]
Triage = Literal[
    "single_returned_candidate",
    "multiple_returned_candidates",
    "no_match_in_queried_cones",
    "incomplete_search",
]
FLUX_UNIT = "erg cm^-2 s^-1"
AGN_TYPES = {
    "agn",
    "seyfert",
    "syg",
    "sy1",
    "sy2",
    "sy 1",
    "sy 2",
    "seyfert 1",
    "seyfert 2",
    "qso",
    "quasar",
    "blazar",
    "bll",
    "bllac",
    "bla",
}
STAR_TYPES = {
    "*",
    "star",
    "v*",
    "fl*",
    "pm*",
    "lm*",
    "rs*",
    "rotv*",
    "tt*",
    "y*o",
    "flare star",
    "variable star",
    "low-mass star",
}
COMPACT_TYPES = {
    "cv*",
    "cv",
    "cataclysmic variable",
    "xb*",
    "xrb",
    "hmxb",
    "lmxb",
    "wd*",
    "ns",
    "pulsar",
}


class FlareBin(Record):
    """A processed mean-flux bin, with elapsed seconds from the EP observation start."""

    start_seconds: Nonnegative
    end_seconds: Positive
    mean_flux_erg_cm2_s: Nonnegative

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start_seconds >= self.end_seconds:
            raise ValueError("flare bin must have positive duration")
        return self


class ProcessedFlare(Record):
    """Reviewed bins and a constant quiescent baseline in the same band and convention."""

    baseline_erg_cm2_s: Nonnegative
    baseline_source: Provenance
    bins: list[FlareBin] = Field(min_length=1)

    @model_validator(mode="after")
    def nonoverlapping(self) -> Self:
        if any(
            a.end_seconds > b.start_seconds for a, b in zip(self.bins, self.bins[1:])
        ):
            raise ValueError("flare bins must be ordered and nonoverlapping")
        return self

    def excess_fluence(self) -> float:
        """Integrate over observed bins, leaving gaps and unobserved tails unconstrained."""
        return math.fsum(
            (b.mean_flux_erg_cm2_s - self.baseline_erg_cm2_s)
            * (b.end_seconds - b.start_seconds)
            for b in self.bins
        )


class StellarPhotometry(Record):
    """Reviewed unabsorbed EP-band excess fluence or extinction-corrected bolometric flux."""

    source: Provenance
    band: EnergyBand
    excess_fluence_erg_cm2: Positive | None = None
    bolometric_flux_erg_cm2_s: Positive | None = None
    processed_flare: ProcessedFlare | None = None

    @model_validator(mode="after")
    def single_fluence_source(self) -> Self:
        if self.processed_flare is not None and self.excess_fluence_erg_cm2 is not None:
            raise ValueError("supply processed flare bins or published excess fluence")
        return self


class PowerLawSpectrum(Record):
    """Reviewed unabsorbed EP photon spectrum spanning both K-correction bands."""

    source: Provenance
    photon_index: float
    valid_band: EnergyBand


class HistoryAttribution(Record):
    measurement: Provenance
    attribution: Provenance
    quiescent_baseline: bool = False
    quality_review: Provenance | None = None


class EPFluxUncertainty(Record):
    """Reported errors on the snapshot's EP flux, in erg cm^-2 s^-1."""

    source: Provenance
    error_minus: Nonnegative
    error_plus: Nonnegative
    confidence: Probability | None = None
    convention: Text | None = None


class StellarDistance(Record):
    """Published or reviewed distance for the proposed stellar system."""

    source: Provenance
    value_pc: Positive
    bounds_pc: tuple[Positive, Positive] | None = None
    interval_convention: Text | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if (
            self.bounds_pc
            and not self.bounds_pc[0] <= self.value_pc <= self.bounds_pc[1]
        ):
            raise ValueError("distance interval must contain its estimate")
        return self


class AgnHostDiagnostic(Record):
    """Reviewed evidence about the host's activity with a cited interpretation."""

    kind: Literal["optical_spectroscopy", "infrared", "radio", "xray", "literature"]
    interpretation: Literal["supports_agn", "conflicts_with_agn"]
    rationale: Text
    source: Provenance


class AgnEventDiagnostic(Record):
    """Independent evidence linking the event to AGN activity or favoring another origin."""

    interpretation: Literal["supports_agn_origin", "disfavors_agn_origin"]
    rationale: Text
    source: Provenance


class FlarePopulation(Record):
    """Reviewer-selected population for this stellar type and EP flux statistic."""

    reference: Provenance
    applicability_review: Provenance
    band: EnergyBand
    absorption: Literal["absorbed", "unabsorbed"]
    statistic: Literal["peak", "mean"]
    lx_min_erg_s: Positive
    lx_max_erg_s: Positive

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.lx_max_erg_s < self.lx_min_erg_s:
            raise ValueError("reversed flare population interval")
        return self


class CounterpartReview(Record):
    """Attributed object-specific evidence supplied after scientific review."""

    identifier: Text
    association_evidence: Provenance
    stellar_photometry: StellarPhotometry | None = None
    # A source-specific, band-matched comparison against a cited flare population.
    flare_population: FlarePopulation | None = None
    # Independent evidence relating the event to activity of this nucleus.
    nuclear_activity_evidence: Provenance | None = None
    stellar_distance: StellarDistance | None = None
    agn_host_diagnostics: list[AgnHostDiagnostic] = Field(default_factory=list)
    agn_event_diagnostics: list[AgnEventDiagnostic] = Field(default_factory=list)


class DossierReview(Record):
    """Attributed human disposition in the history of this snapshot."""

    source: Provenance
    decision: Text


class AssessmentEvidence(Record):
    """Optional reviewed evidence tied to this observation snapshot."""

    observation_evidence_id: Text
    ep_spectrum: PowerLawSpectrum | None = None
    counterparts: list[CounterpartReview] = Field(default_factory=list)
    # Exact provenance of historical rows verified to measure or constrain this EP source.
    same_source_history: list[HistoryAttribution] = Field(default_factory=list)
    ep_flux_uncertainty: EPFluxUncertainty | None = None
    review_history: list[DossierReview] = Field(default_factory=list)


class Luminosity(Record):
    source: Provenance
    distance_method: Literal[
        "Gaia geometric posterior",
        "Planck18 luminosity distance",
        "reviewed stellar distance",
    ]
    distance_pc: float
    distance_bounds_pc: tuple[float, float] | None = None
    value_erg_s: float | None
    rest_frame_value_erg_s: float | None = None
    excess_energy_erg: float | None = None
    excess_energy_distance_bounds_erg: tuple[float, float] | None = None
    # Conditional bounds from distance alone, at fixed published EP flux.
    distance_bounds_erg_s: tuple[float, float] | None = None
    flux_bounds_erg_s: tuple[float, float] | None = None
    endpoint_bounds_erg_s: tuple[float, float] | None = None


class Hypothesis(Record):
    infrared_matches: list[InfraredMatch] = Field(default_factory=list, exclude_if=lambda v: not v)
    name: Literal["stellar_flare", "agn_activity", "other_origin"]
    identifiers: list[str]
    status: Status = "insufficient_evidence"
    evidence_level: Literal[
        "event_supported", "event_consistent", "host_only", "unresolved", "disfavored"
    ] = "unresolved"
    rank: int = 0
    reasons: list[str]
    evidence: list[Provenance]
    host_agn_status: (
        Literal[
            "catalogued_agn",
            "supporting_evidence",
            "conflicting",
            "not_established",
            "insufficient_evidence",
        ]
        | None
    ) = None
    lx_over_lbol: float | None = None
    excess_fluence_erg_cm2: float | None = None
    luminosities: list[Luminosity] = Field(default_factory=list)

    transient_agn_assessment: Status | None = None


class Variability(Record):
    historical: XRayMeasurement
    history_group_key: tuple[str, ...] = ()
    attribution: HistoryAttribution | None = None
    status: Literal[
        "epoch_ratio", "quiescent_ratio", "lower_bound", "not_comparable"
    ] = "not_comparable"
    factor: float | None = None
    # Fixed EP flux, use the reported asymmetric historical flux-error endpoints.
    historical_error_interval: tuple[float, float] | None = None
    endpoint_interval: tuple[float, float] | None = None
    lower_bound_at_ep_lower_endpoint: float | None = None
    band_factor: float | None = None
    compared_flux: NativeQuantity | None = None
    reasons: list[str] = Field(default_factory=list)


class CandidateDossier(Record):
    tdic: TDICEvidence | None = Field(default=None, exclude_if=lambda v: v is None)
    infrared: InfraredAssessment | None = Field(default=None, exclude_if=lambda v: v is None)
    allwise: ArchiveEvidence | None = Field(default=None, exclude_if=lambda value: value is None)
    policy: Literal["ep-assessment-v1"] = "ep-assessment-v1"
    workflow_version: Literal["ep-investigation-v1"] | None = None
    association: AssociationResult
    history: HistoricalInvestigation | None
    counterpart_history: CounterpartHistory | None = None
    gcn_queries: list[ArchiveQueryResult[EventRecord]]
    reviewed_evidence: AssessmentEvidence | None
    flux_band: EnergyBand | None
    triage: Triage = "incomplete_search"
    hypotheses: list[Hypothesis]
    historical_variability: list[Variability]
    limitations: list[str]

    def canonical_json(self) -> str:
        """Serialize captured scientific evidence consistently, excluding run telemetry."""
        return canonical_record_json(self)


def _metadata(obs: Observation, key: str) -> object:
    parameter = obs.metadata.get(key)
    return parameter.value if parameter else None


def _luminosity(distance_pc: float, flux: float) -> float:
    return float(4 * math.pi * (distance_pc * u.pc.to(u.cm)) ** 2 * flux)


def _luminosity_estimate(
    source: Provenance,
    method: Literal[
        "Gaia geometric posterior",
        "Planck18 luminosity distance",
        "reviewed stellar distance",
    ],
    distance: float,
    distance_bounds: tuple[float, float] | None,
    flux: float | None,
    flux_bounds: tuple[float, float] | None,
) -> Luminosity:
    result = Luminosity(
        source=source,
        distance_method=method,
        distance_pc=distance,
        distance_bounds_pc=distance_bounds,
        value_erg_s=_luminosity(distance, flux) if flux is not None else None,
    )
    if flux is None:
        return result
    if distance_bounds:
        lo, hi = distance_bounds
        result.distance_bounds_erg_s = (_luminosity(lo, flux), _luminosity(hi, flux))
    if flux_bounds:
        lo_flux, hi_flux = flux_bounds
        result.flux_bounds_erg_s = (
            _luminosity(distance, lo_flux),
            _luminosity(distance, hi_flux),
        )
        if distance_bounds:
            result.endpoint_bounds_erg_s = (
                _luminosity(distance_bounds[0], lo_flux),
                _luminosity(distance_bounds[1], hi_flux),
            )
    return result


def _assess_group(
    group: Association,
    review: CounterpartReview | None,
    flux: float | None,
    band: EnergyBand | None,
    absorption: object,
    spectrum: PowerLawSpectrum | None,
    statistic: object,
    flux_bounds: tuple[float, float] | None,
) -> list[Hypothesis]:
    rows = [p.source for p in group.measurements]
    evidence = [p for r in rows for p in r.provenance]
    labels = {
        v.strip().casefold()
        for r in rows
        for v in (r.object_type, r.classifications.get("activity"))
        if v
    }
    star, compact, agn = (
        bool(labels & STAR_TYPES),
        bool(labels & COMPACT_TYPES),
        bool(labels & AGN_TYPES),
    )
    types = ", ".join(sorted(labels)) or "unclassified"
    stellar = Hypothesis(
        name="stellar_flare",
        identifiers=group.identifiers,
        evidence=evidence,
        reasons=[f"Catalogue labels: {types}."],
    )
    nuclear = Hypothesis(
        name="agn_activity",
        identifiers=group.identifiers,
        evidence=evidence,
        reasons=[f"Catalogue labels: {types}."],
        host_agn_status="catalogued_agn"
        if agn
        else ("not_established" if labels else "insufficient_evidence"),
    )
    if not agn and labels & {"lin", "liner"}:
        nuclear.reasons.append(
            "A LINER label alone leaves the ionizing source unresolved."
        )
    if star:
        stellar.evidence_level = "host_only"
    if review:
        for hypothesis in (stellar, nuclear):
            hypothesis.evidence.append(review.association_evidence)
    host_diagnostics = review.agn_host_diagnostics if review else []
    host_findings = {d.interpretation for d in host_diagnostics}
    host_support = agn or "supports_agn" in host_findings
    if host_support:
        nuclear.evidence_level = "host_only"
        if (star or compact) or "conflicts_with_agn" in host_findings:
            nuclear.host_agn_status = "conflicting"
        elif not agn:
            nuclear.host_agn_status = "supporting_evidence"
    for diagnostic in host_diagnostics:
        nuclear.evidence.append(diagnostic.source)
        nuclear.reasons.append(diagnostic.rationale)
    reviewed_distance = review.stellar_distance if review else None
    phot = review.stellar_photometry if review and star and not compact else None
    if phot and phot.band != band:
        phot = None
    has_excess_fluence = phot is not None and (
        phot.excess_fluence_erg_cm2 is not None or phot.processed_flare is not None
    )
    if flux is not None or has_excess_fluence:
        if star and not compact and reviewed_distance:
            stellar.evidence.append(reviewed_distance.source)
            stellar.luminosities.append(
                _luminosity_estimate(
                    reviewed_distance.source,
                    "reviewed stellar distance",
                    reviewed_distance.value_pc,
                    reviewed_distance.bounds_pc,
                    flux,
                    flux_bounds,
                )
            )
        for r in rows:
            p = r.provenance[0]
            d = r.original.get("r_med_geo")
            if (
                star
                and not compact
                and reviewed_distance is None
                and p.provider == "Gaia"
                and isinstance(d, (float, int))
                and not isinstance(d, bool)
                and d > 0
            ):
                lo, hi = r.original.get("r_lo_geo"), r.original.get("r_hi_geo")
                bounds = None
                if (
                    isinstance(lo, (float, int))
                    and isinstance(hi, (float, int))
                    and 0 < lo <= d <= hi
                ):
                    bounds = (lo, hi)
                stellar.luminosities.append(
                    _luminosity_estimate(
                        p, "Gaia geometric posterior", d, bounds, flux, flux_bounds
                    )
                )
            if (
                flux is not None
                and (host_support or labels & {"g", "galaxy"})
                and r.redshift is not None
                and r.redshift > 0
                and (r.redshift_flag or "").strip().upper() in ("", "SPEC", "SPECT")
            ):
                distance = float(
                    Planck18.luminosity_distance(r.redshift).to_value(u.pc)
                )
                bounds = None
                if r.redshift_error is not None and r.redshift > r.redshift_error:
                    bounds = (
                        float(
                            Planck18.luminosity_distance(
                                r.redshift - r.redshift_error
                            ).to_value(u.pc)
                        ),
                        float(
                            Planck18.luminosity_distance(
                                r.redshift + r.redshift_error
                            ).to_value(u.pc)
                        ),
                    )
                estimate = _luminosity_estimate(
                    p,
                    "Planck18 luminosity distance",
                    distance,
                    bounds,
                    flux,
                    flux_bounds,
                )
                if (
                    spectrum
                    and absorption == "unabsorbed"
                    and band
                    and spectrum.valid_band.low_kev <= band.low_kev / (1 + r.redshift)
                    and spectrum.valid_band.high_kev >= band.high_kev
                ):
                    estimate.rest_frame_value_erg_s = _luminosity(distance, flux) * (
                        1 + r.redshift
                    ) ** (spectrum.photon_index - 2)
                    nuclear.evidence.append(spectrum.source)
                nuclear.luminosities.append(estimate)
    if phot:
        stellar.evidence.append(phot.source)
        if (
            phot.bolometric_flux_erg_cm2_s is not None
            and flux is not None
            and absorption == "unabsorbed"
        ):
            stellar.lx_over_lbol = flux / phot.bolometric_flux_erg_cm2_s
            if stellar.lx_over_lbol > 1:
                stellar.reasons.append(
                    "A flare can exceed quiescent bolometric luminosity. Compare band, "
                    "duration and energy before excluding it (Osten et al. 2010, "
                    "https://arxiv.org/abs/1007.5300)."
                )
        fluence = phot.excess_fluence_erg_cm2
        if phot.processed_flare:
            stellar.evidence.append(phot.processed_flare.baseline_source)
            fluence = phot.processed_flare.excess_fluence()
            stellar.reasons.append(
                "Signed excess fluence integrated over observed bins."
            )
        stellar.excess_fluence_erg_cm2 = fluence
        if fluence is not None:
            for lum in stellar.luminosities:
                lum.excess_energy_erg = _luminosity(lum.distance_pc, fluence)
                if lum.distance_bounds_pc:
                    lo, hi = lum.distance_bounds_pc
                    endpoints = (_luminosity(lo, fluence), _luminosity(hi, fluence))
                    lum.excess_energy_distance_bounds_erg = (
                        min(endpoints),
                        max(endpoints),
                    )
    if compact:
        stellar.reasons.append(
            "Compact-system classification requires a separate accretion hypothesis."
        )
    population = review.flare_population if review else None
    compatible = False
    if population:
        stellar.evidence.extend([population.reference, population.applicability_review])
        if (
            population.band != band
            or population.absorption != absorption
            or population.statistic != statistic
        ):
            stellar.reasons.append(
                "Reference population and EP band, absorption or flux statistic differ or are unknown."
            )
        elif stellar.luminosities and flux is not None:
            compatible = all(
                population.lx_min_erg_s <= value <= population.lx_max_erg_s
                for lum in stellar.luminosities
                if lum.value_erg_s is not None
                for value in (
                    lum.endpoint_bounds_erg_s
                    or lum.distance_bounds_erg_s
                    or lum.flux_bounds_erg_s
                    or (lum.value_erg_s,)
                )
            )
            stellar.reasons.append(
                "Conditional luminosities fall within the reviewed reference interval."
                if compatible
                else "At least one conditional luminosity falls outside the reviewed reference interval."
            )
    if (
        star
        and not compact
        and not host_support
        and compatible
        and flux is not None
        and flux > 0
    ):
        stellar.status, stellar.evidence_level = "plausible", "event_consistent"
    elif star:
        if flux is None:
            stellar.reasons.append(
                "EP flux, units, energy band or absorption unavailable for scalar luminosity."
            )
        elif not stellar.luminosities:
            stellar.reasons.append("No usable published stellar distance.")
        if not population:
            stellar.reasons.append(
                "No reviewed stellar population comparison supplied."
            )
    event_diagnostics = review.agn_event_diagnostics if review else []
    event_findings = {d.interpretation for d in event_diagnostics}
    for event_diagnostic in event_diagnostics:
        nuclear.evidence.append(event_diagnostic.source)
        nuclear.reasons.append(event_diagnostic.rationale)
    if review and review.nuclear_activity_evidence:
        nuclear.evidence.append(review.nuclear_activity_evidence)
    if len(event_findings) > 1:
        nuclear.reasons.append(
            "Reviewed evidence about the transient origin conflicts."
        )
    elif "disfavors_agn_origin" in event_findings:
        nuclear.status, nuclear.evidence_level = "disfavored", "disfavored"
    elif (
        nuclear.host_agn_status in ("catalogued_agn", "supporting_evidence")
        and "supports_agn_origin" in event_findings
    ):
        nuclear.status, nuclear.evidence_level = "supported", "event_supported"
    elif (
        nuclear.host_agn_status == "catalogued_agn"
        and review
        and review.nuclear_activity_evidence
    ):
        nuclear.status, nuclear.evidence_level = "plausible", "event_consistent"
        nuclear.reasons.append(
            "Reviewed positional attribution and independent nuclear activity evidence."
        )
    else:
        nuclear.reasons.append(
            "Event attribution requires independent evidence of activity in the associated nucleus."
        )
    nuclear.transient_agn_assessment = nuclear.status
    return [stellar, nuclear]


def _time(epoch: Epoch | None) -> Time | None:
    if (
        epoch is None
        or (epoch.scale or "").upper() not in {"UTC", "TT", "TAI", "TCB", "TCG", "TDB"}
        or epoch.scale is None
    ):
        return None
    formats = {
        "iso 8601": "isot",
        "isot": "isot",
        "iso": "iso",
        "mjd": "mjd",
        "jd": "jd",
    }
    fmt = formats.get(epoch.format.lower())
    if fmt is None:
        return None
    try:
        return Time(
            epoch.value.removesuffix("+00:00"),
            format=fmt,
            scale=epoch.scale.lower(),
        ).tai
    except (ValueError, TypeError):
        return None


def _chronology(m: XRayMeasurement) -> tuple[bool, float, float]:
    start = _time(m.epoch)
    return (
        (True, 0, 0) if start is None else (False, float(start.jd1), float(start.jd2))
    )


def _variability(
    obs: Observation,
    m: XRayMeasurement,
    group_key: tuple[str, ...],
    band: EnergyBand | None,
    flux: float | None,
    flux_bounds: tuple[float, float] | None,
    link: HistoryAttribution | None,
) -> Variability:
    out = Variability(historical=m, history_group_key=group_key, attribution=link)
    if link is None:
        out.reasons.append(
            "Source attribution or applicability of positional limit unresolved."
        )
    if m.quality_flags and (link is None or link.quality_review is None):
        out.reasons.append("Historical quality flags require an applicability review.")
    start = _time(m.epoch)
    end = _time(m.end_epoch or m.epoch)
    if (
        start is None
        or end is None
        or start > end
        or obs.timing.obs_time is None
        or end >= Time(obs.timing.obs_time).tai
    ):
        out.reasons.append(
            "An earlier historical epoch with a known time scale is required."
        )
    absorption = {
        "absorption corrected": "unabsorbed",
        "unabsorbed": "unabsorbed",
        "absorbed": "absorbed",
    }
    if (
        absorption.get(m.absorption or "", "unknown")
        != _metadata(obs, "flux_absorption")
        or m.absorption not in absorption
    ):
        out.reasons.append("Compatible absorption conventions are unresolved.")
    estimate = band_flux(m, band) if band else None
    q = estimate.flux if estimate else None
    if q is None:
        out.reasons.append(
            estimate.reason if estimate else "EP energy band unavailable."
        )
    elif q.value <= 0 or q.unit != FLUX_UNIT:
        out.reasons.append(
            "Historical denominator must be positive and in EP energy-flux units."
        )
    if flux == 0 and m.kind == "upper_limit":
        out.reasons.append("Zero EP flux gives no informative enhancement bound.")
    if flux is None:
        out.reasons.append("Usable EP energy flux unavailable.")
    if flux is not None and q is not None and estimate and not out.reasons:
        out.band_factor = estimate.factor
        out.compared_flux = q
        out.factor = flux / q.value
        out.reasons.append(estimate.reason)
        if m.kind == "upper_limit":
            out.status = "lower_bound"
            if flux_bounds and flux_bounds[0] > 0:
                out.lower_bound_at_ep_lower_endpoint = flux_bounds[0] / q.value
            out.reasons.append(
                "Upper-limit confidence applies to the native constraint."
            )
        else:
            out.status = (
                "quiescent_ratio" if link and link.quiescent_baseline else "epoch_ratio"
            )
            if out.status == "epoch_ratio":
                out.reasons.append(
                    "Quiescence has not been established for the historical detection."
                )
            if (
                q.error_minus is not None
                and q.error_plus is not None
                and q.value > q.error_minus
            ):
                lo, hi = q.value - q.error_minus, q.value + q.error_plus
                out.historical_error_interval = (flux / hi, flux / lo)
                if flux_bounds:
                    out.endpoint_interval = (flux_bounds[0] / hi, flux_bounds[1] / lo)
            else:
                out.reasons.append(
                    "A finite ratio interval requires two historical errors and a positive lower flux endpoint."
                )
    return out


def observation_band(observation: Observation) -> EnergyBand | None:
    """Use the observation's resolved band, retaining its metadata on the observation."""
    raw = _metadata(observation, "flux_energy_band_kev")
    return (
        EnergyBand.model_validate(dict(low_kev=raw[0], high_kev=raw[1]))
        if isinstance(raw, list) and len(raw) == 2
        else None
    )


def build_dossier(
    association: AssociationResult,
    *,
    allwise: ArchiveEvidence | None = None,
    allwise_radius_arcsec: float = 3.0,
    history: HistoricalInvestigation | None = None,
    gcn_queries: list[ArchiveQueryResult[EventRecord]] | None = None,
    evidence: AssessmentEvidence | None = None,
    counterpart_history: CounterpartHistory | None = None,
    workflow_version: Literal["ep-investigation-v1"] | None = None,
) -> CandidateDossier:
    """Assess one normalized candidate, retaining evidence and tied alternatives."""
    obs = association.observation
    if evidence and evidence.observation_evidence_id != obs.provenance.evidence_id:
        raise ValueError("review belongs to a different observation")
    if (
        history
        and history.region
        and (
            association.region is None
            or separation_arcsec(history.region.center, association.region.center)
            > 1e-6
        )
    ):
        raise ValueError("history must refer to the candidate direction")
    reviews = {}
    for review in evidence.counterparts if evidence else []:
        matches = [
            i
            for i, g in enumerate(association.alternatives)
            if review.identifier in g.identifiers
        ]
        if len(matches) != 1 or matches[0] in reviews:
            raise ValueError(
                "review must identify exactly one distinct counterpart group"
            )
        reviews[matches[0]] = review
    band = observation_band(obs)
    flux = obs.photometry.flux
    if (
        flux is None
        or flux < 0
        or _metadata(obs, "flux_unit") != FLUX_UNIT
        or band is None
        or obs.provenance.quarantined
    ):
        flux = None
    luminosity_flux = (
        flux
        if _metadata(obs, "flux_absorption") in ("absorbed", "unabsorbed")
        else None
    )
    uncertainty = evidence.ep_flux_uncertainty if evidence else None
    flux_bounds = (
        (max(0.0, flux - uncertainty.error_minus), flux + uncertainty.error_plus)
        if flux is not None and uncertainty
        else None
    )
    hypotheses = [
        h
        for i, g in enumerate(association.alternatives)
        for h in _assess_group(
            g,
            reviews.get(i),
            luminosity_flux,
            band,
            _metadata(obs, "flux_absorption"),
            evidence.ep_spectrum if evidence else None,
            _metadata(obs, "flux_statistic"),
            flux_bounds,
        )
    ]
    hypotheses.append(
        Hypothesis(
            name="other_origin",
            identifiers=[],
            reasons=[
                "Uncatalogued sources and alternative origins, including accretion, TDEs and supernovae, remain open."
            ],
            evidence=[],
        )
    )
    tiers = {
        "event_supported": 0,
        "event_consistent": 1,
        "host_only": 2,
        "unresolved": 3,
        "disfavored": 4,
    }
    hypotheses.sort(key=lambda h: tiers[h.evidence_level])
    ranks = {
        t: i
        for i, t in enumerate(dict.fromkeys(h.evidence_level for h in hypotheses), 1)
    }
    for h in hypotheses:
        h.rank = ranks[h.evidence_level]
    measurements = (
        [(g.key, m) for g in history.groups for m in g.measurements] if history else []
    )
    measurements.sort(key=lambda item: _chronology(item[1]))
    links: dict[int, HistoryAttribution] = {}
    for link in evidence.same_source_history if evidence else []:
        matches = [
            i
            for i, (_, m) in enumerate(measurements)
            if link.measurement in m.provenance
        ]
        if len(matches) != 1 or matches[0] in links:
            raise ValueError(
                "historical attribution must identify one distinct measurement"
            )
        if link.quiescent_baseline and measurements[matches[0]][1].kind != "detection":
            raise ValueError(
                "a quiescent flux baseline requires a historical detection"
            )
        links[matches[0]] = link
    variability = [
        _variability(obs, m, key, band, flux, flux_bounds, links.get(i))
        for i, (key, m) in enumerate(measurements)
    ]
    warnings = [
        "Ranks order evidence strength; hypotheses in a tier share rank. Source identity remains conditional.",
        "Luminosities assume isotropic emission and the proposed host. Endpoint bounds have no joint confidence interpretation.",
    ]
    if uncertainty is None:
        warnings.append(
            "EP flux errors unavailable. Distance and historical flux bounds hold EP flux fixed."
        )
    if obs.photometry.flux is None:
        warnings.append("EP energy flux is missing.")
    if obs.timing.obs_time is None:
        warnings.append(
            "EP observation time is missing; catalogue positions cannot be propagated to the EP epoch."
        )
    flux_band_metadata = obs.metadata.get("flux_energy_band_kev")
    if band and flux_band_metadata and flux_band_metadata.status == "inferred":
        warnings.append(
            "The EP energy band is inferred. Band-dependent results are provisional."
        )
    if _metadata(obs, "flux_absorption") not in ("absorbed", "unabsorbed"):
        warnings.append(
            "EP absorption convention unknown; luminosity and flux-ratio interpretation unavailable."
        )
    if association.status == "incomplete_search":
        warnings.append("Counterpart search incomplete.")
    if association.region is None:
        warnings.append(
            "A usable EP localization and search radius are required for spatial archive queries."
        )
    if not gcn_queries or any(not q.query_complete for q in gcn_queries):
        warnings.append("GCN context absent or incomplete.")
    if (
        not history
        or not history.measurements
        or any(not q.query_complete for q in history.measurements)
    ):
        warnings.append("Historical photometry absent or incomplete.")
    if history and any(v.historical.kind == "upper_limit" for v in variability):
        warnings.append("Point constraints apply at the queried or measured position.")
    if history and any(not q.query_complete for q in history.coverage):
        warnings.append("Historical pointing metadata is incomplete.")
    if counterpart_history:
        if counterpart_history.warning:
            warnings.append(counterpart_history.warning)
        if any(not q.query_complete for q in counterpart_history.measurements):
            warnings.append("Counterpart-position historical evidence is incomplete.")
    triage: Triage = "incomplete_search"
    if association.status == "single_candidate":
        triage = "single_returned_candidate"
    elif association.status == "ambiguous":
        triage = "multiple_returned_candidates"
    elif association.status == "empty_cones":
        triage = "no_match_in_queried_cones"
    infrared = None
    if allwise is not None:
        infrared, wise_links = associate_infrared(association, allwise, allwise_radius_arcsec)
        by_group = {tuple(association.alternatives[i].identifiers): rows
                    for i,rows in wise_links.items()}
        for hypothesis in hypotheses:
            neighbours = by_group.get(tuple(hypothesis.identifiers))
            if neighbours:
                hypothesis.infrared_matches = neighbours
                hypothesis.reasons.append(
                    "AllWISE positional neighbours only. Inspect band flags, extension and "
                    "ambiguity before interpreting colours. No event origin inferred."
                )
    return CandidateDossier(
        allwise=allwise,
        infrared=infrared,
        workflow_version=workflow_version,
        association=association,
        history=history,
        counterpart_history=counterpart_history,
        gcn_queries=gcn_queries or [],
        reviewed_evidence=evidence,
        flux_band=band,
        triage=triage,
        hypotheses=hypotheses,
        historical_variability=variability,
        limitations=warnings,
    )


def reassess_dossier(
    snapshot: CandidateDossier, evidence: AssessmentEvidence | None = None
) -> CandidateDossier:
    """Recompute from captured archive responses and preserve prior review decisions."""
    prior = snapshot.reviewed_evidence
    if evidence is None:
        evidence = prior
    elif prior:
        history = list(prior.review_history)
        for decision in evidence.review_history:
            if decision not in history:
                history.append(decision)
        evidence = evidence.model_copy(update={"review_history": history})
    updated = build_dossier(
        snapshot.association,
        allwise=snapshot.allwise,
        allwise_radius_arcsec=snapshot.infrared.radius_arcsec if snapshot.infrared else 3.0,
        history=snapshot.history,
        gcn_queries=snapshot.gcn_queries,
        evidence=evidence,
        counterpart_history=snapshot.counterpart_history,
        workflow_version=snapshot.workflow_version,
    )
    updated.tdic = snapshot.tdic
    return updated
