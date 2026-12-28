"""M3.0 positional association of processed EP observations and catalogue rows."""

import asyncio
import math
import re
from collections.abc import Callable
from typing import Annotated, Literal

import astropy.units as u  # type: ignore[import-untyped]
from astropy.coordinates import SkyCoord  # type: ignore[import-untyped]
from astropy.time import Time  # type: ignore[import-untyped]
from pydantic import Field

from ep_mcp.adapters.providers import CatalogueProvider
from ep_mcp.models import Positive, Record, Text
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    EquatorialPosition,
    Frame,
)
from ep_mcp.models.observation import Observation
from ep_mcp.services.coordinates import propagate_transverse_motion, transform
from ep_mcp.services.repeated_measurements import deduplicate_measurements

Covariance = tuple[
    float, float, float
]  # east variance, east/north covariance, north variance
Query = ArchiveQueryResult[Counterpart]


class BackgroundDensity(Record):
    """Local homogeneous surface density for the selected catalogue population."""

    sources_per_arcsec2: Positive
    population_and_estimation: Text


class SearchPolicy(Record):
    frame: Frame = Field(description='Frame of an explicit input position. Candidate coordinates use their recorded reference.')
    radius_override_arcsec: Positive | None = None
    padding_arcsec: Annotated[float, Field(ge=0)] = 0
    rationale: Text


class PositionEstimate(Record):
    source: Counterpart
    icrs: EquatorialPosition | None = None
    propagated_to_tcb_jyear: float | None = None
    separation_arcsec: float | None = None
    catalogue_covariance_arcsec2: Covariance | None = None
    score_basis: Literal["combined", "ep_only", "unscored"] = "unscored"
    mahalanobis_squared: float | None = None
    log_density_per_arcsec2: float | None = None
    density_per_arcsec2: float | None = None
    likelihood_ratio: float | None = None
    assumptions: list[str] = Field(default_factory=list)


class Association(Record):
    identifiers: list[str]
    # Representative is first. All independent catalogue measurements remain available.
    measurements: list[PositionEstimate]


POSITION_CAUTIONS = (
    "Catalogue coordinates may identify a transient. Verify the host centroid "
    "independently before interpreting a nuclear offset.",
    "Chance alignment requires a selection-matched population and completeness review. "
    "Mixed catalogue row counts do not estimate a magnitude-limited galaxy density.",
    "A search radius selects records. A containment radius is not a Gaussian sigma.",
)


class AssociationResult(Record):
    methodology: Literal["M3.0-v1"] = "M3.0-v1"
    observation: Observation
    search: SearchPolicy
    region: Cone | None
    epoch_tcb_jyear: float | None
    ep_sigma_arcsec: float | None
    background: BackgroundDensity | None
    queries: list[Query]
    alternatives: list[Association]
    status: Literal["incomplete_search", "empty_cones", "single_candidate", "ambiguous"]
    assumptions: tuple[str, ...] = (
        "Independent local Gaussian errors, circular EP containment and point-like counterparts.",
        "Ranks describe position only. A density ratio uses the supplied homogeneous background.",
        *POSITION_CAUTIONS,
        "Coverage is limited to native-epoch cones and the stated search padding.",
        "Distinct measurements are retained separately. Prefer epoch-propagated positions, "
        "then available covariance, then input order (SIMBAD, NED, Gaia).",
    )


def _variance(radius: float | None, confidence: float | None) -> float | None:
    if radius is None or radius <= 0 or confidence is None or not 0 < confidence < 1:
        return None
    return radius**2 / (-2 * math.log1p(-confidence))


def _gaia_covariance(row: Counterpart, dt: float) -> Covariance | None:
    """Project the DR3 east/north covariance with the linear motion Jacobian."""
    data = row.original
    axes = ["ra", "dec"] + (["pmra", "pmdec"] if dt else [])
    matrix = [[0.0] * len(axes) for _ in axes]
    for i, axis in enumerate(axes):
        error = data.get(axis + "_error")
        if not isinstance(error, (float, int)) or error < 0:
            return None
        matrix[i][i] = (error / 1000) ** 2
        for j in range(i):
            correlation = data.get(f"{axes[j]}_{axis}_corr")
            if not isinstance(correlation, (float, int)) or abs(correlation) > 1:
                return None
            matrix[i][j] = matrix[j][i] = correlation * math.sqrt(
                matrix[i][i] * matrix[j][j]
            )
    a, b, c = matrix[0][0], matrix[0][1], matrix[1][1]
    if dt:
        a += 2 * dt * matrix[0][2] + dt**2 * matrix[2][2]
        b += dt * (matrix[0][3] + matrix[1][2]) + dt**2 * matrix[2][3]
        c += 2 * dt * matrix[1][3] + dt**2 * matrix[3][3]
    return (a, b, c) if a >= 0 and c >= 0 and a * c >= b * b else None


def _estimate(
    row: Counterpart,
    center: EquatorialPosition,
    epoch: float | None,
    ep_var: float | None,
    background: BackgroundDensity | None,
) -> PositionEstimate:
    out = PositionEstimate(source=row)
    loc = row.localization
    if loc is None:
        out.assumptions.append("Catalogue position unavailable.")
        return out
    pos = EquatorialPosition(ra_deg=loc.ra_deg, dec_deg=loc.dec_deg, frame="ICRS")
    var = _variance(loc.radius_arcsec, loc.confidence)
    cov = None if var is None else (var, 0.0, var)
    if row.provenance[0].provider.casefold() == "gaia":
        ref = row.original.get("ref_epoch")
        if (
            not isinstance(ref, (int, float))
            or loc.reference_epoch is None
            or (
                loc.reference_epoch.format != "jyear"
                or loc.reference_epoch.scale != "TCB"
                or float(loc.reference_epoch.value) != ref
            )
        ):
            raise ValueError("expected a native Gaia reference-epoch cone result")
        dt = epoch - ref if epoch is not None else 0.0
        cov = _gaia_covariance(row, dt)
        if dt:
            east, north = row.original.get("pmra"), row.original.get("pmdec")
            if isinstance(east, (int, float)) and isinstance(north, (int, float)):
                pos = propagate_transverse_motion(pos, east, north, dt)
                out.propagated_to_tcb_jyear = epoch
                out.assumptions.append(
                    "Constant transverse motion, first-order tangent covariance; "
                    "perspective acceleration and apparent parallax omitted."
                )
            else:
                cov = None
                out.assumptions.append(
                    "Proper motion missing. Separation uses native epoch."
                )
        elif epoch is None:
            out.assumptions.append(
                "Observation epoch missing. Using Gaia reference epoch."
            )
    else:
        out.assumptions.append("Using reported ICRS position without epoch correction.")
    out.icrs = pos
    star = SkyCoord(pos.ra_deg, pos.dec_deg, unit=u.deg)
    ep = SkyCoord(center.ra_deg, center.dec_deg, unit=u.deg)
    sep = float(star.separation(ep).arcsec)
    out.separation_arcsec = sep
    out.catalogue_covariance_arcsec2 = cov
    if ep_var is None:
        out.assumptions.append("EP containment unavailable for Gaussian scoring.")
        return out
    if cov is None:
        out.assumptions.append(
            "EP-only conditional density. Catalogue uncertainty unresolved."
        )
    out.score_basis = "ep_only" if cov is None else "combined"
    a, b, c = cov or (0.0, 0.0, 0.0)
    a += ep_var
    c += ep_var
    bearing = star.position_angle(ep).rad
    x, y = sep * math.sin(bearing), sep * math.cos(bearing)
    det = a * c - b * b
    out.mahalanobis_squared = (c * x * x - 2 * b * x * y + a * y * y) / det
    out.log_density_per_arcsec2 = -out.mahalanobis_squared / 2 - math.log(
        2 * math.pi * math.sqrt(det)
    )
    out.density_per_arcsec2 = math.exp(out.log_density_per_arcsec2)
    if background:
        out.likelihood_ratio = out.density_per_arcsec2 / background.sources_per_arcsec2
    return out


def _keys(row: Counterpart) -> set[str]:
    # Bare numbers (including Gaia's numeric alias) are provider-local.
    p = row.provenance[0]
    keys = {f"{p.provider}/{p.release or ''}/{p.record_id}"}
    for name in (row.name, *row.aliases):
        if name:
            canonical = " ".join(name.split())
            if re.match(
                r"^(?:Gaia DR[123]|HD|HIP|NGC|IC|2MASS|SDSS|WISEA)\s+\S", canonical
            ) or re.fullmatch(r"3C [0-9]+", canonical):
                keys.add(canonical)
    return keys


def _group(estimates: list[PositionEstimate]) -> list[Association]:
    groups: dict[int, tuple[set[str], list[PositionEstimate]]] = {}
    group_ids: dict[str, int] = {}
    for group_id, estimate in enumerate(estimates):
        keys = _keys(estimate.source)
        members = []
        for previous in sorted({group_ids[key] for key in keys if key in group_ids}):
            other, rows = groups.pop(previous)
            keys.update(other)
            members.extend(rows)
        members.append(estimate)
        groups[group_id] = (keys, members)
        for key in keys:
            group_ids[key] = group_id
    alternatives = []
    for keys, rows in groups.values():
        identities = {
            (r.source.provenance[0].provider, r.source.provenance[0].record_id)
            for r in rows
        }
        if len({provider for provider, _ in identities}) < len(identities):
            for r in rows:
                r.assumptions.append(
                    "Conflicting catalogue identities. Cross-identification unresolved."
                )
                alternatives.append(
                    Association(identifiers=sorted(_keys(r.source)), measurements=[r])
                )
            continue
        rows.sort(
            key=lambda r: (
                r.icrs is None,
                r.propagated_to_tcb_jyear is None,
                r.catalogue_covariance_arcsec2 is None,
            )
        )
        alternatives.append(Association(identifiers=sorted(keys), measurements=rows))

    def order(group: Association) -> tuple[bool, float, list[str]]:
        density = group.measurements[0].log_density_per_arcsec2
        return density is None, -(density or 0), group.identifiers

    return sorted(alternatives, key=order)


def association_region(observation: Observation, search: SearchPolicy) -> Cone:
    """Resolve the shared search geometry without querying a provider."""
    loc = observation.localization
    if observation.provenance.quarantined or loc.ra is None or loc.dec is None:
        raise ValueError("association requires a usable processed EP position")
    reference = observation.metadata.get("coordinate_reference")
    # Older snapshots may omit the convention. EP exports use equatorial J2000.
    native_frame: Frame = "FK5_J2000"
    if reference is not None:
        if reference.value == "ICRS":
            native_frame = "ICRS"
        elif reference.value not in ("equatorial J2000", "FK5_J2000"):
            raise ValueError("association requires a supported coordinate reference")
    center = transform(
        EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame=native_frame), "ICRS"
    )
    radius = loc.radius_arcsec.value if loc.radius_arcsec else None
    footprint = search.radius_override_arcsec or radius
    if not footprint:
        raise ValueError(
            "supply an attributed search radius for missing EP localization error"
        )
    return Cone(center=center, radius=footprint + search.padding_arcsec, unit="arcsec")


async def associate(
    observation: Observation,
    *,
    simbad: CatalogueProvider,
    ned: CatalogueProvider,
    gaia: CatalogueProvider,
    search: SearchPolicy,
    background: BackgroundDensity | None = None,
    exclude: Callable[[Counterpart], bool] | None = None,
) -> AssociationResult:
    """Query all three bounded native cones and retain results in provider order."""
    region = association_region(observation, search)
    center = region.center
    loc = observation.localization
    reported = loc.reported_radius_arcsec
    radius = reported.value if reported else None
    confidence = observation.metadata.get("pos_err_containment_probability")
    p = confidence.value if confidence else None
    var = _variance(radius, float(p) if isinstance(p, (int, float)) else None)
    epoch = (
        float(Time(observation.timing.obs_time).tcb.jyear)
        if observation.timing.obs_time
        else None
    )
    queries = list(
        await asyncio.gather(
            *(provider.cone_search(region) for provider in (simbad, ned, gaia))
        )
    )
    estimates = []
    omitted = []
    for row in deduplicate_measurements(
        row for query in queries for row in query.items if exclude is None or not exclude(row)
    ):
        try:
            estimates.append(_estimate(row, center, epoch, var, background))
        except (ValueError, ArithmeticError):
            omitted.extend(row.provenance)
    if omitted:
        for index, query in enumerate(queries):
            if any(
                source in omitted for row in query.items for source in row.provenance
            ):
                queries[index] = query.model_copy(
                    update={
                        "outcome": query.outcome.model_copy(
                            update={"status": "partial"}
                        ),
                        "warnings": (
                            *query.warnings,
                            "Unusable catalogue astrometry was omitted from ranking.",
                        ),
                    }
                )
    alternatives = _group(estimates)
    result = AssociationResult(
        observation=observation,
        search=search,
        region=region,
        epoch_tcb_jyear=epoch,
        ep_sigma_arcsec=math.sqrt(var) if var else None,
        background=background,
        queries=queries,
        alternatives=alternatives,
        status="incomplete_search",
    )
    if all(q.query_complete for q in queries):
        result.status = (
            "empty_cones"
            if not alternatives
            else ("single_candidate" if len(alternatives) == 1 else "ambiguous")
        )
    return result
