"""Compare the frozen historical archive products with independent published records."""

import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path

from scipy.integrate import quad  # type: ignore[import-untyped]

from ep_mcp.models import EnergyBand, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    EquatorialPosition,
    ObservationCoverage,
    XRayMeasurement,
)
from ep_mcp.services.history import HistoricalInvestigation, assemble_history
from ep_mcp.services.metadata import MetadataResolver

from .cases import DIRECTORY, ROOT, Case, load_manifest
from .literature import archive_comparison_guard, evaluate_literature

Query = ArchiveQueryResult[XRayMeasurement]
Coverage = ArchiveQueryResult[ObservationCoverage]
REFERENCE = DIRECTORY / "references"
SNAPSHOT = DIRECTORY / "archive-snapshot.json.gz"
TARGET_BAND = EnergyBand(low_kev=0.5, high_kev=2)


class CaseSnapshot(Record):
    measurements: dict[str, Query]
    coverage: list[Coverage]


class Snapshot(Record):
    dataset_id: str
    version: str
    cases: dict[str, CaseSnapshot]


def selected(query: Query, record_id: str, field: str) -> XRayMeasurement:
    (match,) = [
        m
        for m in query.items
        if (m.provenance[0].record_id, m.provenance[0].field_locator)
        == (record_id, field)
    ]
    return match


def catalogue_reference(name: str) -> dict[str, str]:
    raw = gzip.decompress((REFERENCE / f"{name}.tsv.gz").read_bytes()).decode()
    header, _, _, row = [
        line for line in raw.splitlines() if line and not line.startswith("#")
    ]
    return {
        k: v.strip() for k, v in zip(header.split("\t"), row.split("\t"), strict=True)
    }


def angular_offset(first: EquatorialPosition, ra: float, dec: float) -> float:
    """Compute the separation of two ICRS directions by the haversine rule."""
    p1, p2 = math.radians(first.dec_deg), math.radians(dec)
    dl = math.radians(ra - first.ra_deg)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    )
    return math.degrees(2 * math.asin(min(1.0, math.sqrt(a)))) * 3600


def catalogue_audit(
    case: Case,
    snap: CaseSnapshot,
    operation: str,
    source: str,
    ident: str,
    field: str,
    coordinates: tuple[str, str],
    exposure_key: str,
    *,
    combined: bool = False,
) -> dict[str, object]:
    reference = catalogue_reference(operation)
    m = selected(snap.measurements[operation], reference[ident], field)
    assert m.position is not None and m.exposure is not None and m.band is not None
    native = m.position.original
    published_sky = [float(reference[key]) for key in coordinates]
    result: dict[str, object] = {
        "case": case.id,
        "operation": operation,
        "reference_file": f"{operation}.tsv.gz",
        "id": reference[ident],
        "field": field,
        "source": source,
        "published_coordinates_deg": published_sky,
        "native_coordinates_deg": [native["ra_deg"], native["dec_deg"]],
        "normalized_icrs_coordinates_deg": [m.position.ra_deg, m.position.dec_deg],
        "published_value": float(reference["MLFlux1" if combined else field]),
        "measured_value": m.measurement.value,
        "unit": m.measurement.unit,
        "band_kev": [m.band.low_kev, m.band.high_kev],
        "absorption": m.absorption,
        "published_exposure_s": float(reference[exposure_key]),
        "normalized_exposure_s": m.exposure.value,
        "independent_icrs_separation_arcsec": angular_offset(
            case.position, m.position.ra_deg, m.position.dec_deg
        ),
        "provider_separation_arcsec": m.original["separation_arcsec"],
        "epoch": m.epoch,
        "observation_id": m.observation_id,
    }
    if combined:
        assert (
            m.measurement.error_minus is not None
            and m.measurement.error_plus is not None
        )
        result["published_combined_error"] = float(reference["s_MLFlux1"])
        result["mean_of_normalized_asymmetric_errors"] = (
            m.measurement.error_minus + m.measurement.error_plus
        ) / 2
        result["normalized_asymmetric_errors"] = [
            m.measurement.error_minus,
            m.measurement.error_plus,
        ]
    elif "e_" + field in reference:
        result["published_error"] = float(reference["e_" + field])
        result["normalized_error"] = m.measurement.error_plus
    if operation == "2rxs":
        result["survey_sequence"] = reference["Seq"]
        if field == "Fluxp":
            result["published_exsas_exponent"] = float(reference["Gammap"])
            result["normalized_photon_index"] = m.photon_index
    if operation == "2rxp":
        result["published_observation_id"] = reference["ObsID"]
    return result


def upper_limit_audit(snap: CaseSnapshot) -> list[dict[str, object]]:
    checks = []
    for release in ("dr1", "dr2"):
        ref = json.loads((REFERENCE / f"blank-{release}.json").read_text())
        for field in ("UL_B", "UL_S"):
            query = snap.measurements[f"{release}_limit"]
            m = selected(query, ref["dr_survey"], field)
            assert m.exposure is not None and m.band is not None
            checks.append(
                {
                    "release": ref["dr_survey"],
                    "field": field,
                    "coverage": query.outcome.coverage,
                    "native_value": ref[field],
                    "mapped_value": m.measurement.value,
                    "unit": m.measurement.unit,
                    "band_kev": [m.band.low_kev, m.band.high_kev],
                    "native_exposure_s": ref["Exposure"],
                    "mapped_exposure_s": m.exposure.value,
                    "confidence": m.confidence,
                    "confidence_convention": m.confidence_convention,
                    "model": m.spectral_model,
                    "column": m.absorption,
                    "background": m.statistic,
                    "native_near_source_flag": ref["Flag_pos"],
                    "mapped_quality_flags": m.quality_flags,
                }
            )
    return checks


def hiligt_audit(snap: CaseSnapshot) -> dict[str, object]:
    (reference,) = json.loads((REFERENCE / "hiligt-rass.json").read_text())
    result = snap.measurements["hiligt_rass"]
    rate = selected(result, reference["_obsid"], "[0]._ul")
    flux = selected(result, reference["_obsid"], "[0]._ul_flux")
    return {
        "obs_id": rate.observation_id,
        "observing_bounds": [rate.epoch, rate.end_epoch],
        "published_bounds": [reference["_start_date"], reference["_end_date"]],
        "exposure_s": rate.exposure.value if rate.exposure else None,
        "native_exposure_s": float(reference["_exptime"]),
        "native_rate": float(reference["_ul"]),
        "mapped_rate": rate.measurement,
        "native_flux": reference["_ul_flux"],
        "mapped_flux": flux.measurement,
        "native_band_kev": [reference["_elow"], reference["_ehigh"]],
        "mapped_band": flux.band,
        "native_spectral_model": reference["_model"],
        "model": flux.spectral_model,
        "column": flux.absorption,
        "native_sigma": float(reference["_ulsig"]),
        "mapped_confidence": flux.confidence,
        "mapped_confidence_convention": flux.confidence_convention,
    }


def operation_summary(key: str, query: Query | Coverage) -> dict[str, object]:
    return {
        "operation_key": key,
        "provider": query.outcome.provider,
        "release": query.outcome.release,
        "status": query.outcome.status,
        "coverage": query.outcome.coverage,
        "complete": query.query_complete,
        "truncated": query.truncated,
        "detail": query.outcome.detail,
        "warnings": query.warnings,
        "returned": len(query.items),
        "detections": sum(
            isinstance(i, XRayMeasurement) and i.kind == "detection"
            for i in query.items
        ),
        "limits": sum(
            isinstance(i, XRayMeasurement) and i.kind == "upper_limit"
            for i in query.items
        ),
    }


def case_report(
    case: Case, frozen: CaseSnapshot
) -> tuple[HistoricalInvestigation, dict[str, object]]:
    region = Cone(center=case.position, radius=270, unit="arcsec")
    queries = [frozen.measurements[k] for k in case.operations if k != "rosmaster"]
    history = assemble_history(region, queries, frozen.coverage, TARGET_BAND)
    return history, {
        "case": case.id,
        "operations": [
            *(
                operation_summary(k, frozen.measurements[k])
                for k in case.operations
                if k != "rosmaster"
            ),
            *(operation_summary("rosmaster", q) for q in frozen.coverage),
        ],
        "groups": [
            {
                "basis": g.basis,
                "key": g.key,
                "measurements": len(g.measurements),
                "providers": sorted(
                    {p.provider for m in g.measurements for p in m.provenance}
                ),
            }
            for g in history.groups
        ],
        "joint_variability_inferred": False,
        "band_estimate_counts": {
            state: sum(estimate.status == state for estimate in history.band_estimates)
            for state in ("native_band", "converted", "not_comparable")
        },
    }


def evaluate(snapshot_path: Path) -> dict[str, object]:
    manifest = load_manifest()
    data = gzip.decompress(snapshot_path.read_bytes())
    snapshot = Snapshot.model_validate_json(data)
    cases = {case.id: case for case in manifest.cases}
    if (snapshot.dataset_id, snapshot.version) != (
        manifest.dataset_id,
        manifest.version,
    ) or set(snapshot.cases) != cases.keys():
        raise ValueError("frozen inputs do not match the manifest release")
    reports = {
        key: case_report(case, snapshot.cases[key]) for key, case in cases.items()
    }
    archive = snapshot.cases
    quasar = archive["3c273"]
    rosat_history = reports["3c273"][0]
    (converted,) = [b for b in rosat_history.band_estimates if b.status == "converted"]
    assert (
        converted.native.photon_index is not None and converted.native.band is not None
    )
    exponent = 1 + float(catalogue_reference("2rxs")["Gammap"])

    def integrand(energy: float) -> float:
        return math.pow(energy, exponent)

    reference_factor = quad(integrand, 0.5, 2)[0] / quad(integrand, 0.1, 2.4)[0]
    repeated = assemble_history(
        rosat_history.region,
        [*rosat_history.measurements, quasar.measurements["2rxs"]],
        rosat_history.coverage,
        TARGET_BAND,
    )
    (hri,) = [
        item
        for query in quasar.coverage
        for item in query.items
        if item.observation_id == "RH701971N00"
    ]
    (pleiades,) = archive["pleiades-target"].measurements["pleiades"].items
    pleiades_native = pleiades.original["row"]
    assert isinstance(pleiades_native, dict)
    refs = {
        "pleiades": ROOT / "tests/fixtures/mission_tables/pleiades.xml",
        "rosmaster": ROOT / "tests/fixtures/mission_tables/rosmaster.xml",
    }
    lower, _, deeper, _ = upper_checks = upper_limit_audit(
        archive["erass-blank-position"]
    )
    l_exp, d_exp = (
        float(str(lower["native_exposure_s"])),
        float(str(deeper["native_exposure_s"])),
    )
    l_ul, d_ul = float(str(lower["native_value"])), float(str(deeper["native_value"]))
    resolver = MetadataResolver(ROOT / "config/scientific_defaults.yaml")
    same_survey_rate = selected(
        quasar.measurements["hiligt_rass"], "931734", "[0]._crate"
    )
    same_survey_flux = selected(
        quasar.measurements["hiligt_rass"], "931734", "[0]._crate_flux"
    )
    return {
        "dataset_id": manifest.dataset_id,
        "version": manifest.version,
        "review_status": manifest.review_status,
        "manifest_sha256": hashlib.sha256(
            (DIRECTORY / "manifest.yaml").read_bytes()
        ).hexdigest(),
        "archive_snapshot_decompressed_sha256": hashlib.sha256(data).hexdigest(),
        "reference_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted([*REFERENCE.iterdir(), *refs.values()])
        },
        "cases": [report for _, report in reports.values()],
        "catalogue_checks": [
            catalogue_audit(
                cases["3c273"],
                quasar,
                "2rxs",
                manifest.cases[0].sources[0],
                "2RXS",
                field,
                ("RAJ2000", "DEJ2000"),
                "ExpTime",
            )
            for field in ("CRate", "Fluxp")
        ]
        + [
            catalogue_audit(
                cases["3c273"],
                quasar,
                "2rxp",
                "https://heasarc.gsfc.nasa.gov/W3Browse/rosat/rospspc.html",
                "2RXP",
                "Crate",
                ("RAJ2000", "DEJ2000"),
                "ExpTime",
            ),
            catalogue_audit(
                cases["cen-a"],
                archive["cen-a"],
                "erass1",
                "https://doi.org/10.1051/0004-6361/202347165",
                "DetUId",
                "ml_flux_1",
                ("RA_ICRS", "DE_ICRS"),
                "MLExp1",
                combined=True,
            ),
        ],
        "coverage_checks": {
            "rosmaster": {
                "observation_id": hri.observation_id,
                "instrument": hri.instrument,
                "exposure_s": hri.exposure.value if hri.exposure else None,
                "native_t_min": hri.original["t_min"],
                "native_t_max": hri.original["t_max"],
                "coverage": quasar.coverage[0].outcome.coverage,
                "reference": str(refs["rosmaster"].relative_to(ROOT)),
            },
            "casa_native_reply": json.loads((REFERENCE / "casa.json").read_text()),
            "casa_mapped_coverage": archive["cas-a-dr1-footprint"]
            .measurements["dr1_limit"]
            .outcome.coverage,
        },
        "pleiades_limit": {
            "record_id": pleiades.provenance[0].record_id,
            "value": pleiades.measurement.value,
            "unit": pleiades.measurement.unit,
            "confidence": pleiades.confidence,
            "band": pleiades.band,
            "qualifier": pleiades_native["limit_count_rate"],
            "reference": str(refs["pleiades"].relative_to(ROOT)),
        },
        "eROSITA_limit_checks": upper_checks,
        "hiligt_limit_check": hiligt_audit(archive["rass-limit-position"]),
        "hiligt_2rxs_crosscheck": {
            "2rxs_native_sequence": catalogue_reference("2rxs")["Seq"],
            "hiligt_observation_id": same_survey_rate.observation_id,
            "2rxs_native_rate": float(catalogue_reference("2rxs")["CRate"]),
            "2rxs_native_rate_error": float(catalogue_reference("2rxs")["e_CRate"]),
            "hiligt_rate": same_survey_rate.measurement,
            "hiligt_flux": same_survey_flux.measurement,
            "hiligt_band": same_survey_flux.band,
            "hiligt_epoch": same_survey_rate.epoch,
            "hiligt_end_epoch": same_survey_rate.end_epoch,
            "hiligt_exposure": same_survey_rate.exposure,
            "hiligt_spectral_model": same_survey_flux.spectral_model,
        },
        "exposure_dependence": {
            "dr2_over_dr1_exposure": d_exp / l_exp,
            "dr2_over_dr1_smooth_limit": d_ul / l_ul,
            "inverse_sqrt_exposure_reference_only": math.sqrt(l_exp / d_exp),
        },
        "cross_mission_and_deduplication": {
            "rosat_band_factor": converted.factor,
            "independent_quadrature_factor": reference_factor,
            "rosat_band_flux": converted.flux,
            "target_band": TARGET_BAND,
            "nominal_rosat_groups": len(rosat_history.groups),
            "retained_rosat_measurements": sum(
                len(g.measurements) for g in rosat_history.groups
            ),
            "after_exact_rosat_replay": sum(
                len(g.measurements) for g in repeated.groups
            ),
            "cross_mission_flux_ratio": None,
            "cross_mission_limitations": [
                "shared datasets are not independent measurement epochs",
                "different response and band",
                "unverified absorption conventions or epoch scales",
                "positional or extraction applicability is unresolved",
            ],
            "real_archive_synthetic_wxt_guard": {
                key: archive_comparison_guard(reports[key][0], resolver)
                for key in ("3c273", "cen-a")
            },
        },
        "literature_variability": [
            {
                "source": replay.source,
                "scope": replay.scope,
                "comparisons": evaluate_literature(
                    DIRECTORY / replay.reference, resolver
                ),
            }
            for replay in manifest.literature_replays
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = (
        json.dumps(
            evaluate(args.snapshot),
            indent=2,
            sort_keys=True,
            allow_nan=False,
            default=lambda value: value.model_dump(mode="json"),
        )
        + "\n"
    )
    if args.output:
        args.output.write_text(result)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
