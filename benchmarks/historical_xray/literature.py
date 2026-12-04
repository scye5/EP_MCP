"""Replay the published flux pairs through the existing EP assessment interface."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml  # type: ignore[import-untyped]
from astropy.time import Time  # type: ignore[import-untyped]

from ep_mcp.models import EnergyBand, Epoch, Provenance, ProviderOutcome, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    EquatorialPosition,
    NativeQuantity,
    XRayMeasurement,
    archive_request_id,
)
from ep_mcp.models.observation import SourceContext, SourceObservation
from ep_mcp.services.assessment import (
    AssessmentEvidence,
    EPFluxUncertainty,
    HistoryAttribution,
    _variability,
    build_dossier,
)
from ep_mcp.services.association import AssociationResult, SearchPolicy
from ep_mcp.services.history import HistoricalInvestigation, assemble_history
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize

STAMP = datetime(2026, 12, 3, tzinfo=UTC)


class PublishedMeasurement(Record):
    obs_id: str
    mission: str
    mjd: str
    exposure_s: float
    flux: float
    model: str
    upper_limit: bool = False
    confidence: float | None = None
    error_minus: float | None = None
    error_plus: float | None = None


class Pair(Record):
    id: str
    earlier: str
    later: str
    expected: Literal["epoch_ratio", "lower_bound"]


class PublishedSeries(Record):
    source: str
    table: str
    locator: str
    target: str
    position: EquatorialPosition
    band: EnergyBand
    band_frame: Literal["rest"]
    absorption: Literal["unabsorbed"]
    flux_unit: str
    published_epoch_definition: str
    published_detection_error_convention: str
    measurements: dict[str, PublishedMeasurement]
    comparisons: list[Pair]


def reference_evidence(
    series: PublishedSeries, row: PublishedMeasurement
) -> Provenance:
    return Provenance(
        evidence_id=f"{series.target}/{row.obs_id}/Table-C2",
        provider="Liu et al. (2023)",
        record_id=row.obs_id,
        source_url=series.table,
        retrieved_at=STAMP,
        field_locator=f"Table C.2 / {row.obs_id}",
        extraction_method="independent published table transcription",
    )


def run_comparison(
    series: PublishedSeries,
    pair: Pair,
    resolver: MetadataResolver,
    *,
    chronological: bool = True,
    control: Literal["count_rate", "disjoint_band", "no_coverage"] | None = None,
) -> dict[str, object]:
    earlier, later = series.measurements[pair.earlier], series.measurements[pair.later]
    region = Cone(center=series.position, radius=1, unit="arcsec")
    # Mid-MJD ordering spans days to months here. UTC is an explicit replay assumption;
    # the published timestamp is retained, and a second run checks a missing time scale.
    raw = SourceObservation(
        id=pair.id,
        ra=series.position.ra_deg,
        dec=series.position.dec_deg,
        flux=later.flux,
        obs_time=Time(later.mjd, format="mjd", scale="utc").isot,
    )
    context = SourceContext(
        origin=series.table,
        release="Table C.2",
        serializer="unknown",
        retrieved_at=STAMP,
        synthetic=control is not None,
    )
    obs = normalize(
        raw,
        context,
        resolver,
        MeasurementMetadata(
            evidence=f"{series.locator}, intrinsic flux in matched rest-frame band",
            flux_absorption=series.absorption,
            flux_energy_band_kev=(series.band.low_kev, series.band.high_kev),
        ),
    )
    association = AssociationResult(
        observation=obs,
        search=SearchPolicy(frame="ICRS", rationale="Literature flux replay"),
        region=region,
        epoch_tcb_jyear=None,
        ep_sigma_arcsec=None,
        background=None,
        queries=[],
        alternatives=[],
        status="empty_cones",
    )
    source = reference_evidence(series, earlier)
    if control:
        source = source.model_copy(
            update={"extraction_method": f"synthetic guard {control}"}
        )
    historical = XRayMeasurement(
        kind="upper_limit" if earlier.upper_limit else "detection",
        quantity="count_rate" if control == "count_rate" else "energy_flux",
        mission=earlier.mission,
        observation_id=earlier.obs_id,
        measurement=NativeQuantity(
            value=earlier.flux,
            unit="ct/s" if control == "count_rate" else series.flux_unit,
            error_minus=earlier.error_minus,
            error_plus=earlier.error_plus,
        ),
        epoch=Epoch(
            value=earlier.mjd, format="mjd", scale="UTC" if chronological else None
        ),
        band=EnergyBand(low_kev=2.3, high_kev=5)
        if control == "disjoint_band"
        else series.band,
        exposure=NativeQuantity(value=earlier.exposure_s, unit="s"),
        absorption=series.absorption,
        spectral_model=earlier.model,
        confidence=earlier.confidence,
        confidence_convention="one-sided 3 sigma"
        if earlier.upper_limit
        else series.published_detection_error_convention,
        provenance=[source],
        original={
            "published_mjd": earlier.mjd,
            "published_time_scale": None,
            "band_frame": series.band_frame,
        },
    )
    outcome = ProviderOutcome(
        provider=source.provider,
        operation="query_history",
        query={"position": series.position.model_dump(mode="json")},
        status="empty"
        if control == "no_coverage"
        else "nondetection"
        if earlier.upper_limit
        else "ok",
        coverage="no_coverage" if control == "no_coverage" else "unknown",
    )
    query = ArchiveQueryResult[XRayMeasurement](
        request_id=archive_request_id(outcome),
        outcome=outcome,
        items=[] if control == "no_coverage" else [historical],
    )
    assert later.error_minus is not None and later.error_plus is not None
    review = AssessmentEvidence(
        observation_evidence_id=obs.provenance.evidence_id,
        ep_flux_uncertainty=EPFluxUncertainty(
            source=reference_evidence(series, later),
            error_minus=later.error_minus,
            error_plus=later.error_plus,
            confidence=0.90,
            convention=series.published_detection_error_convention,
        ),
        same_source_history=[]
        if control == "no_coverage"
        else [HistoryAttribution(measurement=source, attribution=source)],
    )
    dossier = build_dossier(
        association,
        history=assemble_history(region, [query], [], series.band),
        evidence=review,
    )
    factor = (
        None
        if control or not chronological
        else float(Decimal(str(later.flux)) / Decimal(str(earlier.flux)))
    )
    result = dossier.historical_variability
    comparison = result[0] if result else None
    expected = (
        ("no_comparison" if control == "no_coverage" else "not_comparable")
        if control or not chronological
        else pair.expected
    )
    actual = comparison.status if comparison else "no_comparison"
    return {
        "id": control or (pair.id if chronological else "unresolved-time-scale"),
        "evidence_type": "synthetic_guard" if control else "published_flux_replay",
        "earlier_observation": earlier.obs_id,
        "later_observation": later.obs_id,
        "expected_status": expected,
        "status": actual,
        "independent_factor": factor,
        "factor": comparison.factor if comparison else None,
        "endpoint_interval": comparison.endpoint_interval if comparison else None,
        "lower_bound_at_later_lower_endpoint": comparison.lower_bound_at_ep_lower_endpoint
        if comparison
        else None,
        "native_limit_confidence": earlier.confidence if earlier.upper_limit else None,
        "reasons": comparison.reasons
        if comparison
        else ["No measurement supplied by the coverage control."],
    }


def evaluate_literature(
    path: Path, resolver: MetadataResolver
) -> list[dict[str, object]]:
    series = PublishedSeries.model_validate(yaml.safe_load(path.read_text()))
    return [
        *(run_comparison(series, pair, resolver) for pair in series.comparisons),
        run_comparison(series, series.comparisons[1], resolver, chronological=False),
        run_comparison(series, series.comparisons[1], resolver, control="count_rate"),
        run_comparison(
            series, series.comparisons[1], resolver, control="disjoint_band"
        ),
        run_comparison(series, series.comparisons[1], resolver, control="no_coverage"),
    ]


def archive_comparison_guard(
    history: HistoricalInvestigation, resolver: MetadataResolver
) -> list[dict[str, object]]:
    """Apply the ratio gates to real history with an explicitly synthetic WXT comparator."""
    assert history.region is not None
    pos = history.region.center
    band = EnergyBand(low_kev=0.5, high_kev=4)
    later = normalize(
        SourceObservation(
            ra=pos.ra_deg, dec=pos.dec_deg, flux=1e-11, obs_time="2026-01-01T00:00:00Z"
        ),
        SourceContext(
            origin="Synthetic WXT comparator",
            release="M6.3 control",
            serializer="native",
            retrieved_at=STAMP,
            synthetic=True,
            instrument="WXT",
        ),
        resolver,
        MeasurementMetadata(
            evidence="Synthetic WXT comparator",
            flux_absorption="unabsorbed",
            flux_energy_band_kev=(band.low_kev, band.high_kev),
        ),
    )
    outputs: list[dict[str, object]] = []
    for group in history.groups:
        for m in group.measurements:
            decision = _variability(
                later, m, group.key, band, later.photometry.flux, None, None
            )
            outputs.append(
                {
                    "record_id": m.provenance[0].record_id,
                    "field": m.provenance[0].field_locator,
                    "provider": m.provenance[0].provider,
                    "status": decision.status,
                    "factor": decision.factor,
                    "reasons": decision.reasons,
                }
            )
    return outputs
