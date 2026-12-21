"""Group historical evidence for a single candidate before counting observations."""

import math
from collections.abc import Iterable
from typing import Literal

from pydantic import Field

from ep_mcp.adapters.providers import ObservationCoverageProvider, XRayArchiveProvider
from ep_mcp.models import EnergyBand, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    EquatorialPosition,
    Cone,
    NativeQuantity,
    ObservationCoverage,
    XRayMeasurement,
)
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.repeated_measurements import deduplicate_measurements


class HistoryGroup(Record):
    """Alternative measurements remain available with their own units and provenance."""

    basis: Literal["observation_id", "overlapping_dataset", "source_record"]
    key: tuple[str, ...]
    measurements: list[XRayMeasurement]


def group_history(
    results: Iterable[ArchiveQueryResult[XRayMeasurement]],
) -> list[HistoryGroup]:
    """Group evidence for ONE target. An overlapping dataset has unknown observation count.

    RASS identifiers can refer to fields and eRASS1 tile IDs can cover multiple
    detections. DR2 incorporates DR1. Native targeted PSPC products may omit an
    observation ID or use a different naming system from HiLIGT.
    """
    entries: list[tuple[ArchiveQueryResult[XRayMeasurement], XRayMeasurement]] = []
    center = None
    for result in results:
        if not result.items:
            continue
        position = EquatorialPosition.model_validate(
            result.outcome.query.get("position")
        )
        if center is not None and separation_arcsec(position, center) > 1e-6:
            raise ValueError(
                "history grouping requires queries for the same target position"
            )
        center = position
        entries.extend((result, item) for item in result.items)
    providers_by_pointing: dict[str, set[str]] = {}
    for result, m in entries:
        pointing = _pointing(result, m)
        if pointing:
            providers_by_pointing.setdefault(pointing, set()).add(
                result.outcome.provider
            )
    groups: dict[tuple[str, ...], HistoryGroup] = {}
    for result, m in entries:
        origin = result.outcome.provider
        release = result.outcome.release
        mission = str(m.original.get("archive_mission") or m.mission or origin)
        pointing = _pointing(result, m)
        basis: Literal["overlapping_dataset", "observation_id", "source_record"]
        key: tuple[str, ...]
        if origin == "eROSITA" or origin == "HiLIGT" and mission == "eROSITA":
            key = ("eROSITA", "eRASS surveys including eRASS1")
            basis = "overlapping_dataset"
        elif (
            origin == "ROSAT"
            and release == "2RXS"
            or origin == "HiLIGT"
            and mission == "RosatSurvey"
        ):
            key = ("ROSAT", "RASS")
            basis = "overlapping_dataset"
        elif pointing and len(providers_by_pointing[pointing]) > 1:
            key = ("ROSAT", "pointed", pointing)
            basis = "overlapping_dataset"
        elif m.observation_id:
            key = (mission, m.observation_id)
            basis = "observation_id"
        else:
            key = (origin, release or "", m.provenance[0].record_id)
            basis = "source_record"
        if key not in groups:
            groups[key] = HistoryGroup(basis=basis, key=key, measurements=[])
        groups[key].measurements.append(m)
    for group in groups.values():
        group.measurements = deduplicate_measurements(
            group.measurements, field_scoped=True
        )
    return list(groups.values())


def _pointing(
    result: ArchiveQueryResult[XRayMeasurement], item: XRayMeasurement
) -> str | None:
    if result.outcome.provider == "ROSAT" and result.outcome.release in (
        "2RXP",
        "PLEIADXRAY (1996)",
    ):
        return item.instrument
    mission = item.original.get("archive_mission")
    if result.outcome.provider == "HiLIGT" and mission in (
        "RosatPointedPSPC",
        "RosatPointedHRI",
    ):
        return "PSPC" if mission == "RosatPointedPSPC" else "HRI"
    return None


class BandFlux(Record):
    """Native evidence and its conditional energy-flux estimate in the requested band."""

    native: XRayMeasurement
    band: EnergyBand
    status: Literal["native_band", "converted", "not_comparable"]
    reason: str
    factor: float | None = None
    flux: NativeQuantity | None = None


def band_flux(native: XRayMeasurement, band: EnergyBand) -> BandFlux:
    """Scale an integrated energy flux at fixed spectral shape, within its fitted band."""
    result = BandFlux(native=native, band=band, status="not_comparable", reason="")
    source = native.band
    if (
        native.mission == "eROSITA"
        and native.statistic == "smooth background"
        and "near detected source" in native.quality_flags
    ):
        result.reason = (
            "The eROSITA smooth-background limit near a detected source "
            "cannot constrain a hypothetical additional source."
        )
    elif native.quantity != "energy_flux":
        result.reason = "A count or photon rate requires a response or documented conversion factor."
    elif source is None:
        result.reason = "Native energy band is unknown."
    elif source == band:
        result.status, result.reason = (
            "native_band",
            "Published flux in requested band.",
        )
        result.factor, result.flux = 1.0, native.measurement
    elif native.absorption not in ("absorption corrected", "unabsorbed"):
        result.reason = (
            "Absorption convention or energy-dependent transmission is unresolved."
        )
    elif native.spectral_model != "power law" or native.photon_index is None:
        result.reason = "A measurement-specific power-law photon index is required."
    elif band.low_kev < source.low_kev or band.high_kev > source.high_kev:
        result.reason = "Requested band extends outside the published band."
    else:
        # Evaluate both integrals relative to the dominant endpoint so large
        # exponents cannot overflow. expm1 preserves precision near Gamma=2.
        exponent = 2 - native.photon_index
        widths = [math.log(b.high_kev / b.low_kev) for b in (band, source)]
        if exponent == 0:
            factor = widths[0] / widths[1]
        else:
            endpoint_ratio = (
                band.high_kev / source.high_kev
                if exponent > 0
                else band.low_kev / source.low_kev
            )
            factor = math.exp(exponent * math.log(endpoint_ratio)) * (
                math.expm1(-abs(exponent) * widths[0])
                / math.expm1(-abs(exponent) * widths[1])
            )
        if factor == 0:
            result.reason = "Band integral underflows numerical precision."
            return result
        q = native.measurement
        result.flux = NativeQuantity(
            value=q.value * factor,
            unit=q.unit,
            error_minus=None if q.error_minus is None else q.error_minus * factor,
            error_plus=None if q.error_plus is None else q.error_plus * factor,
        )
        result.factor, result.status = factor, "converted"
        result.reason = (
            "Unabsorbed power law at fixed published index. Errors and limit "
            "confidence are conditional on that shape; index uncertainty is excluded."
        )
    return result


class HistoricalInvestigation(Record):
    methodology: Literal["history-v1"] = "history-v1"
    region: Cone | None
    measurements: list[ArchiveQueryResult[XRayMeasurement]]
    coverage: list[ArchiveQueryResult[ObservationCoverage]]
    groups: list[HistoryGroup]
    target_band: EnergyBand | None
    band_estimates: list[BandFlux]

    def comparison_warnings(self) -> list[str]:
        """Surface limits on flux comparisons even for direct archive calls."""
        if self.target_band is None:
            if any(group.measurements for group in self.groups):
                return [
                    "Native measurements only. Supply target_band and check absorption "
                    "before computing flux ratios."
                ]
            return []
        return list(
            dict.fromkeys(
                f"Exclude {estimate.native.quantity} from target-band flux ratios: "
                f"{estimate.reason}"
                for estimate in self.band_estimates
                if estimate.status == "not_comparable"
            )
        )


class CounterpartHistory(Record):
    """Point evidence conditional on an explicitly chosen catalogue association."""

    identifier: str
    position: EquatorialPosition | None = None
    reused_candidate_center: bool = False
    measurements: list[ArchiveQueryResult[XRayMeasurement]] = Field(
        default_factory=list
    )
    groups: list[HistoryGroup] = Field(default_factory=list)
    warning: str | None = None


async def investigate_history(
    region: Cone,
    providers: Iterable[XRayArchiveProvider],
    *,
    coverage_providers: Iterable[ObservationCoverageProvider] = (),
    target_band: EnergyBand | None = None,
) -> HistoricalInvestigation:
    """Query open adapters at the center. Coverage searches use the full region.

    Native query statuses describe individual operations. An empty catalogue,
    an explicit upper limit and an image footprint remain independent evidence.
    """
    measurements = [
        await provider.query_history(region.center) for provider in providers
    ]
    coverage = [
        await provider.query_coverage(region) for provider in coverage_providers
    ]
    return assemble_history(region, measurements, coverage, target_band)


def assemble_history(
    region: Cone | None,
    measurements: list[ArchiveQueryResult[XRayMeasurement]],
    coverage: list[ArchiveQueryResult[ObservationCoverage]],
    target_band: EnergyBand | None,
) -> HistoricalInvestigation:
    """Group existing measurements and project them into the requested band."""
    groups = group_history(measurements)
    estimates = (
        [band_flux(m, target_band) for g in groups for m in g.measurements]
        if target_band
        else []
    )
    return HistoricalInvestigation(
        region=region,
        measurements=measurements,
        coverage=coverage,
        groups=groups,
        target_band=target_band,
        band_estimates=estimates,
    )
