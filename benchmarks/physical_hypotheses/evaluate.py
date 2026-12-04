"""Replay public evidence, score scoped labels, and evaluate conditional physics."""

import argparse
import asyncio
import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Literal, TypeAlias

from pydantic import JsonValue, TypeAdapter

from benchmarks.counterparts.cases import DIRECTORY as CONE_DIRECTORY
from benchmarks.counterparts.cases import POLICY, STAMP
from benchmarks.counterparts.cases import load_manifest as load_cones
from benchmarks.counterparts.evaluate import SNAPSHOT, Snapshot, run_case
from benchmarks.physical_hypotheses.cases import (
    CATALOGUES,
    DIRECTORY,
    MANIFEST,
    Case,
    Outcome,
    load_manifest,
)
from ep_mcp.models import Provenance
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Counterpart,
    EquatorialPosition,
    NativeQuantity,
    XRayMeasurement,
)
from ep_mcp.models.observation import (
    ScientificParameter,
    SourceContext,
    SourceObservation,
)
from ep_mcp.services.assessment import (
    AssessmentEvidence,
    CandidateDossier,
    CounterpartReview,
    EPFluxUncertainty,
    HistoryAttribution,
    StellarPhotometry,
    build_dossier,
)
from ep_mcp.services.association import (
    Association,
    AssociationResult,
    PositionEstimate,
    SearchPolicy,
)
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.history import HistoricalInvestigation, HistoryGroup
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize

Query = ArchiveQueryResult[Counterpart]
NamedCatalogue: TypeAlias = dict[str, dict[str, Query]]
Axis = Literal["flare", "agn_host", "enhanced"]
AXES: tuple[Axis, ...] = ("flare", "agn_host", "enhanced")
OUTCOMES: tuple[Outcome, ...] = (
    "stellar_flare_candidate",
    "known_stellar_xray_source",
    "agn_candidate",
    "known_agn_with_enhanced_xray_activity",
    "other_astrophysical_source",
    "unresolved",
)
PARSEC_CM = 3.0856775814913673e18
SOLAR_LUMINOSITY_ERG_S = 3.828e33
DISTANCE_TABLE = "https://cdsarc.cds.unistra.fr/viz-bin/cat/I/352#/browse"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def proof(provider: str, record: str, url: str, locator: str) -> Provenance:
    return Provenance(
        evidence_id=f"m64:{provider}:{record}:{locator}",
        provider=provider,
        record_id=record,
        source_url=url,
        retrieved_at=STAMP,
        field_locator=locator,
        extraction_method="public reference transcription",
    )


def gaia_distance(path: Path) -> Counterpart:
    lines = [
        line
        for line in path.read_text().splitlines()
        if line and not line.startswith("#")
    ]
    header, units, _, row = list(csv.reader(lines, delimiter="\t"))
    if header != ["Source", "rgeo", "b_rgeo", "B_rgeo"] or units[1:] != [
        "pc",
        "pc",
        "pc",
    ]:
        raise ValueError(f"unexpected Gaia distance table layout or units in {path}")
    source_id, median, lower, upper = (entry.strip() for entry in row)
    distance, lo, hi = float(median), float(lower), float(upper)
    if not source_id.isdigit() or not 0 < lo <= distance <= hi < math.inf:
        raise ValueError(f"unexpected Gaia distances in {path}")
    name = f"Gaia EDR3 {source_id}"
    return Counterpart(
        name=name,
        provenance=[
            proof(
                "Gaia",
                name,
                DISTANCE_TABLE,
                "I/352/gedr3dis Source and distance quantiles",
            ).model_copy(update={"response_sha256": sha256(path), "release": "EDR3"})
        ],
        original={
            "Source": source_id,
            "rgeo": median,
            "b_rgeo": lower,
            "B_rgeo": upper,
            "r_med_geo": distance,
            "r_lo_geo": lo,
            "r_hi_geo": hi,
        },
    )


def position(row: Counterpart) -> EquatorialPosition | None:
    if row.localization is None:
        return None
    return EquatorialPosition(
        ra_deg=row.localization.ra_deg, dec_deg=row.localization.dec_deg, frame="ICRS"
    )


def grouped(rows: list[Counterpart]) -> Association:
    names = sorted({name for row in rows for name in (row.name, *row.aliases) if name})
    return Association(
        identifiers=names,
        measurements=[PositionEstimate(source=row, icrs=position(row)) for row in rows],
    )


def named_or_reported(
    case: Case,
    named: NamedCatalogue,
    resolver: MetadataResolver,
    *,
    conditional: bool = False,
) -> AssociationResult:
    queries: list[Query] = []
    if case.named:
        queries = list(named[case.named].values())
        rows = [item for query in queries for item in query.items]
        if case.distance_snapshot:
            rows.append(gaia_distance(DIRECTORY / case.distance_snapshot))
        groups = [grouped(rows)] if rows else []
        basis = "Name-resolved published targets. Published cross-identifications link rows. No independent blind localization search."
    else:
        groups = [
            grouped(
                [
                    Counterpart(
                        name=name,
                        object_type="Star",
                        provenance=[
                            proof(
                                "GCN",
                                name,
                                case.references[0],
                                "reported counterpart alternatives",
                            )
                        ],
                    )
                ]
            )
            for name in case.reported_alternatives
        ]
        basis = "Publicly reported alternatives. No scored X-ray localization."
    flux = case.flux
    origin = flux.source if flux else case.references[0]
    raw = SourceObservation(
        id=case.id,
        flux=flux.value if flux else None,
        obs_id=flux.observation_id if flux else None,
    )
    normalized = normalize(
        raw,
        SourceContext(
            origin=origin,
            serializer="native",
            release="m64-public-reference-v1",
            retrieved_at=STAMP,
            synthetic=False,
        ),
        resolver,
        MeasurementMetadata(
            evidence=f"{origin} / {flux.locator}",
            flux_statistic=flux.statistic,
            flux_energy_band_kev=flux.band,
        )
        if flux
        else None,
    )
    if flux is not None:
        metadata = normalized.metadata
        locator = f"{flux.source} / {flux.locator}"
        metadata["flux_unit"] = ScientificParameter[JsonValue](
            value="erg cm^-2 s^-1", status="confirmed", evidence=locator
        )
        if flux.band_interpreted:
            metadata["flux_energy_band_kev"] = ScientificParameter[JsonValue](
                value=list(flux.band),
                status="inferred",
                evidence=locator,
                assumptions=(flux.convention,),
            )
        if conditional:
            metadata["flux_absorption"] = ScientificParameter[JsonValue](
                value="unabsorbed",
                status="inferred",
                evidence=locator,
                assumptions=("Assumed for conditional numerical replay only.",),
            )
    return AssociationResult(
        observation=normalized,
        region=None,
        search=SearchPolicy(frame="ICRS", rationale=basis),
        epoch_tcb_jyear=None,
        ep_sigma_arcsec=None,
        background=None,
        queries=queries,
        alternatives=groups,
        status="ambiguous" if len(groups) > 1 else "incomplete_search",
        assumptions=(basis,),
    )


def lx(distance_pc: float, flux: float) -> float:
    return math.tau * 2 * flux * (distance_pc * PARSEC_CM) ** 2


def bolometric_flux(case: Case) -> tuple[float, float] | None:
    if case.bolometric_solar and case.published_distance_pc:
        luminosity, error = case.bolometric_solar
        area = lx(case.published_distance_pc, 1)
        return (
            luminosity * SOLAR_LUMINOSITY_ERG_S / area,
            error * SOLAR_LUMINOSITY_ERG_S / area,
        )
    return None


def literature_history(
    case: Case,
) -> tuple[HistoricalInvestigation | None, list[HistoryAttribution]]:
    flux = case.flux
    if not (
        flux
        and case.comparison_flux
        and case.comparison_epoch
        and case.comparison_description
    ):
        return None, []
    source = proof(
        "X-ray literature", case.id, flux.source, case.comparison_description
    )
    errors = case.comparison_errors
    history = XRayMeasurement(
        kind="detection",
        quantity="energy_flux",
        band=flux.energy_band,
        measurement=NativeQuantity(
            value=case.comparison_flux,
            unit="erg cm^-2 s^-1",
            error_minus=errors[0] if errors else None,
            error_plus=errors[1] if errors else None,
        ),
        observation_id=case.comparison_observation_id,
        epoch=case.comparison_epoch,
        statistic="mean",
        provenance=[source],
    )
    investigation = HistoricalInvestigation(
        region=None,
        measurements=[],
        coverage=[],
        target_band=flux.energy_band,
        band_estimates=[],
        groups=[
            HistoryGroup(
                basis="source_record",
                key=(case.id, "literature"),
                measurements=[history],
            )
        ],
    )
    return investigation, [
        HistoryAttribution(
            measurement=source,
            attribution=proof(
                "X-ray literature",
                case.id,
                flux.source,
                "same published target and fitted component",
            ),
        )
    ]


def physical_dossier(case: Case, association: AssociationResult) -> CandidateDossier:
    flux = case.flux
    if flux is None:
        return build_dossier(association)
    errors = flux.errors
    flux_proof = proof("X-ray literature", case.id, flux.source, flux.locator)
    bolometric = bolometric_flux(case)
    reviews = []
    if bolometric and case.bolometric_source and len(association.alternatives) == 1:
        reviews.append(
            CounterpartReview(
                identifier=association.alternatives[0].identifiers[0],
                association_evidence=proof(
                    "Identity literature",
                    case.id,
                    case.references[0],
                    "published target",
                ),
                stellar_photometry=StellarPhotometry(
                    source=proof(
                        "Bolometric literature",
                        case.id,
                        case.bolometric_source,
                        "SED luminosity and adopted distance",
                    ),
                    band=flux.energy_band,
                    bolometric_flux_erg_cm2_s=bolometric[0],
                ),
            )
        )
    history, links = literature_history(case)
    return build_dossier(
        association,
        history=history,
        evidence=AssessmentEvidence(
            observation_evidence_id=association.observation.provenance.evidence_id,
            ep_flux_uncertainty=EPFluxUncertainty(
                source=flux_proof,
                error_minus=errors[0],
                error_plus=errors[1],
                convention=flux.convention,
            )
            if errors
            else None,
            counterparts=reviews,
            same_source_history=links,
        ),
    )


def flat_lcdm_pc(z: float) -> float:
    """Independent midpoint integration, using matter and Lambda only."""
    step = z / 1024
    integral = (
        sum(
            1 / math.sqrt(0.30966 * (1 + (i + 0.5) * step) ** 3 + 1 - 0.30966)
            for i in range(1024)
        )
        * step
    )
    return 299792.458 / 67.66 * integral * (1 + z) * 1e6


def numerical_check(case: Case, dossier: CandidateDossier) -> dict[str, object]:
    flux = case.flux
    if flux is None:
        return {}
    results: dict[str, object] = {}
    if case.comparison_flux:
        results["literature_flux_comparison"] = {
            "current_over_comparison": flux.value / case.comparison_flux,
            "comparison_flux": case.comparison_flux,
            "scope": case.comparison_description,
        }
    bolometric = bolometric_flux(case)
    for hypothesis in dossier.hypotheses:
        for estimate in hypothesis.luminosities:
            if (
                estimate.distance_method == "Gaia geometric posterior"
                and case.distance_snapshot
            ):
                row = gaia_distance(DIRECTORY / case.distance_snapshot)
                distance, lo, hi = (
                    float(str(row.original[k]))
                    for k in ("r_med_geo", "r_lo_geo", "r_hi_geo")
                )
                results["gaia_distance_pc"] = {
                    "median": distance,
                    "p16": lo,
                    "p84": hi,
                    "source": row.name,
                }
                results["independent_lx_erg_s"] = lx(distance, flux.value)
                results["distance_only_lx_erg_s"] = [
                    lx(lo, flux.value),
                    lx(hi, flux.value),
                ]
                if flux.errors:
                    low_flux = max(0, flux.value - flux.errors[0])
                    high_flux = flux.value + flux.errors[1]
                    results["flux_only_lx_erg_s"] = [
                        lx(distance, low_flux),
                        lx(distance, high_flux),
                    ]
                    results["joint_endpoints_lx_erg_s"] = [
                        lx(lo, low_flux),
                        lx(hi, high_flux),
                    ]
                    if bolometric:
                        central, error = bolometric
                        results["conditional_lx_over_lbol"] = flux.value / central
                        results["lx_over_lbol_endpoints"] = [
                            low_flux / (central + error),
                            high_flux / (central - error),
                        ]
                if case.published_distance_pc and case.published_luminosity_erg_s:
                    old_distance_lx = lx(case.published_distance_pc, flux.value)
                    results["published_distance_check"] = {
                        "published_pc": case.published_distance_pc,
                        "derived_at_published_pc": old_distance_lx,
                        "published_lx_erg_s": case.published_luminosity_erg_s,
                        "gaia_over_published_distance_lx": lx(distance, flux.value)
                        / old_distance_lx,
                    }
            elif estimate.distance_method == "Planck18 luminosity distance":
                z = next(
                    row.source.redshift
                    for group in dossier.association.alternatives
                    for row in group.measurements
                    if estimate.source in row.source.provenance
                    and row.source.redshift is not None
                )
                distance = flat_lcdm_pc(z)
                results["flat_matter_lambda_check"] = {
                    "redshift": z,
                    "distance_pc": distance,
                    "lx_erg_s": lx(distance, flux.value),
                    "model": "Midpoint integration with H0=67.66, Omega_m=0.30966, no neutrino or radiation terms.",
                }
    return results


def name_key(name: str) -> str:
    return "".join(name.casefold().split())


def association_audit(case: Case, association: AssociationResult) -> dict[str, object]:
    expected = {name_key(name) for name in case.identity}
    groups = []
    for group in association.alternatives:
        positions = [row.icrs for row in group.measurements if row.icrs is not None]
        groups.append(
            {
                "identifiers": group.identifiers,
                "reference_alias_present": bool(
                    expected & {name_key(n) for n in group.identifiers}
                ),
                "separations": [
                    {
                        "source": row.source.name,
                        "provider": row.source.provenance[0].provider,
                        "source_url": row.source.provenance[0].source_url,
                        "object_type": row.source.object_type,
                        "classifications": row.source.classifications,
                        "references": row.source.references,
                        "redshift": row.source.redshift,
                        "redshift_error": row.source.redshift_error,
                        "redshift_flag": row.source.redshift_flag,
                        "redshift_frame": row.source.redshift_frame,
                        "xray_separation_arcsec": row.separation_arcsec,
                        "propagated_to_tcb_jyear": row.propagated_to_tcb_jyear,
                    }
                    for row in group.measurements
                ],
                "catalogue_pair_separation_arcsec": separation_arcsec(*positions)
                if case.named and len(positions) == 2
                else None,
            }
        )
    return {
        "status": association.status,
        "rationale": association.search.rationale,
        "reference_alias_groups": sum(
            bool(g["reference_alias_present"]) for g in groups
        ),
        "groups": groups,
        "providers": [
            {
                "provider": q.outcome.provider,
                "status": q.outcome.status,
                "warnings": q.warnings,
            }
            for q in association.queries
        ],
    }


def predictions(dossier: CandidateDossier) -> tuple[Outcome, dict[Axis, bool | None]]:
    """Project existing assessment levels onto evaluation labels without reference input."""
    associations = dossier.association.alternatives
    if len(associations) != 1:
        return "unresolved", dict.fromkeys(AXES)
    stellar = next(h for h in dossier.hypotheses if h.name == "stellar_flare")
    agn = next(h for h in dossier.hypotheses if h.name == "agn_activity")
    stellar_host = stellar.evidence_level == "host_only"
    agn_host = agn.host_agn_status in {"catalogued_agn", "supporting_evidence"}
    event_flare = stellar.status in {"plausible", "supported"}
    event_agn = agn.transient_agn_assessment in {"plausible", "supported"}
    # Event origin support alone cannot confirm an enhancement over a baseline.
    enhancement = event_agn and any(
        v.status == "quiescent_ratio"
        and v.factor is not None
        and v.factor > 1
        and v.endpoint_interval is not None
        and v.endpoint_interval[0] > 1
        for v in dossier.historical_variability
    )
    outcome: Outcome = "unresolved"
    if event_flare:
        outcome = "stellar_flare_candidate"
    elif enhancement:
        outcome = "known_agn_with_enhanced_xray_activity"
    elif agn_host:
        outcome = "agn_candidate"
    elif stellar_host and dossier.association.observation.photometry.flux is not None:
        outcome = "known_stellar_xray_source"
    return outcome, {
        "flare": True
        if event_flare
        else False
        if stellar.status == "disfavored"
        else None,
        "agn_host": True
        if agn_host
        else False
        if stellar_host and agn.host_agn_status == "not_established"
        else None,
        "enhanced": True if enhancement else None,
    }


def divide(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def score_axis(
    axis: Axis, rows: list[tuple[Case, dict[Axis, bool | None]]]
) -> dict[str, object]:
    classified = {
        (True, True): 0,
        (True, False): 0,
        (False, True): 0,
        (False, False): 0,
    }
    abstentions = {True: 0, False: 0}
    unlabelled = 0
    dispositions: dict[str, list[str]] = {
        "false_positive": [],
        "false_negative": [],
        "abstained_on_positive": [],
        "abstained_on_negative": [],
    }
    for case, prediction in rows:
        truth = {
            "flare": case.flare,
            "agn_host": case.agn_host,
            "enhanced": case.enhanced,
        }[axis]
        if truth is None:
            unlabelled += 1
            continue
        reported = prediction[axis]
        if reported is None:
            abstentions[truth] += 1
            dispositions[
                "abstained_on_positive" if truth else "abstained_on_negative"
            ].append(case.id)
        else:
            classified[truth, reported] += 1
            if reported != truth:
                dispositions["false_negative" if truth else "false_positive"].append(
                    case.id
                )
    tp, fn = classified[True, True], classified[True, False]
    fp, tn = classified[False, True], classified[False, False]
    labelled = len(rows) - unlabelled
    return {
        "confusion_truth_rows_prediction_columns": {
            "positive": {
                "positive": tp,
                "negative": fn,
                "abstained": abstentions[True],
            },
            "negative": {
                "positive": fp,
                "negative": tn,
                "abstained": abstentions[False],
            },
        },
        "labelled": labelled,
        "unlabelled": unlabelled,
        "precision": divide(tp, tp + fp),
        "recall_at_labelled_cases": divide(tp, tp + fn + abstentions[True]),
        "recall_given_classified": divide(tp, tp + fn),
        "unresolved_frequency_at_labelled_cases": divide(
            sum(abstentions.values()), labelled
        ),
        "case_ids": dispositions,
        "calibration": None,
    }


def outcome_confusion(
    rows: list[tuple[Case, Outcome]],
) -> dict[Outcome, dict[Outcome, int]]:
    matrix = {truth: dict.fromkeys(OUTCOMES, 0) for truth in OUTCOMES}
    for case, prediction in rows:
        matrix[case.outcome][prediction] += 1
    return matrix


async def evaluate() -> dict[str, object]:
    manifest = load_manifest()
    resolver = MetadataResolver(POLICY)
    named = TypeAdapter(NamedCatalogue).validate_json(CATALOGUES.read_bytes())
    cone_snapshot = Snapshot.model_validate_json(SNAPSHOT.read_bytes())
    cones = {case.id: case for case in load_cones().cases}
    rows = []
    outcomes = []
    output = []
    for case in manifest.cases:
        if case.cone:
            association = await run_case(
                cones[case.cone], resolver, cone_snapshot.cases[case.cone]
            )
        else:
            association = named_or_reported(case, named, resolver)
        dossier = physical_dossier(case, association)
        outcome, prediction = predictions(dossier)
        checks = {}
        if case.flux:
            conditional = physical_dossier(
                case, named_or_reported(case, named, resolver, conditional=True)
            )
            checks = {
                "assumption": "Treat nominal fitted flux as unabsorbed for a numerical check only. Excluded from classification scores.",
                "absorption": conditional.association.observation.metadata[
                    "flux_absorption"
                ].model_dump(mode="json"),
                "hypotheses": [
                    h.model_dump(mode="json")
                    for h in conditional.hypotheses
                    if h.luminosities
                ],
                "independent_calculation": numerical_check(case, conditional),
            }
        rows.append((case, prediction))
        outcomes.append((case, outcome))
        metadata = dossier.association.observation.metadata
        output.append(
            {
                "case": case.model_dump(mode="json", exclude_none=True),
                "association": association_audit(case, association),
                "prediction": outcome,
                "binary_predictions": prediction,
                "triage": dossier.triage,
                "observed_flux_metadata": {
                    key: metadata[key].model_dump(mode="json")
                    for key in (
                        "flux_unit",
                        "flux_statistic",
                        "flux_absorption",
                        "flux_energy_band_kev",
                    )
                    if key in metadata
                },
                "baseline_hypotheses": [
                    h.model_dump(mode="json", exclude={"evidence"})
                    for h in dossier.hypotheses
                ],
                "baseline_historical_assessments": [
                    v.model_dump(mode="json") for v in dossier.historical_variability
                ],
                "limitations": dossier.limitations,
                "conditional_physics": checks,
            }
        )
    return {
        "dataset_id": manifest.dataset_id,
        "version": manifest.version,
        "input_sha256": {
            str(path.relative_to(DIRECTORY.parents[1])): sha256(path)
            for path in (
                MANIFEST,
                CATALOGUES,
                SNAPSHOT,
                CONE_DIRECTORY / "manifest.yaml",
                POLICY,
                *sorted(DIRECTORY.glob("gaia-*.tsv")),
            )
        },
        "cases": output,
        "metrics": {axis: score_axis(axis, rows) for axis in AXES},
        "outcome_confusion_truth_rows_prediction_columns": outcome_confusion(outcomes),
        "unresolved_outcome_frequency": divide(
            sum(row["prediction"] == "unresolved" for row in output), len(output)
        ),
        "wxt_numerical_temporal_validation": "not_available",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DIRECTORY / "results.json")
    results = asyncio.run(evaluate())
    parser.parse_args().output.write_text(
        json.dumps(results, indent=2, sort_keys=True, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
