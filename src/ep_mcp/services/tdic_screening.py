"""Screen processed WXT detections using the existing positional archive evidence."""

from __future__ import annotations

import asyncio
import math
import re
from typing import Literal

from pydantic import Field, JsonValue

from ep_mcp.models import Provenance, Record
from ep_mcp.models.archive import ArchiveQueryResult, CatalogueSourceCount, Cone, Counterpart, EquatorialPosition
from ep_mcp.models.observation import Observation
from ep_mcp.models.screening import (
    CounterpartEntry,
    EvaluationCase,
    FieldContext,
    GAIA_DENSITY_AREA_DEG2,
    GaiaMeasurement,
    ScreeningCandidate,
    ScreeningLocalization,
    ScreeningResult,
    SimbadClassification,
)
from ep_mcp.services.association import Association, AssociationResult
from ep_mcp.services.candidate_investigation import DEFAULT_SEARCH
from ep_mcp.services.investigation import Investigation
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.published_ep import notice_alias
from ep_mcp.services.screening import ScreeningService


class TDICScreeningResult(ScreeningResult):
    discovery: Provenance
    discovered_count: int
    selected_count: int
    insufficient_inputs: dict[str, str] = Field(default_factory=dict)
    associations: dict[str, AssociationResult] = Field(default_factory=dict)
    gaia_density: dict[str, GaiaDensityEvidence] = Field(default_factory=dict)
    excluded_ned_transients: dict[str, list[Counterpart]] = Field(default_factory=dict)


class GaiaDensityEvidence(Record):
    status: Literal["measured", "incomplete_count", "incomplete_matching_cone", "unavailable"]
    count_query: ArchiveQueryResult[CatalogueSourceCount] | None = None
    area_deg2: float = GAIA_DENSITY_AREA_DEG2
    sources_per_deg2: float | None = None


def density_evidence(
    count: ArchiveQueryResult[CatalogueSourceCount] | None,
    matching: ArchiveQueryResult[Counterpart],
) -> GaiaDensityEvidence:
    if count is None:
        return GaiaDensityEvidence(status="unavailable")
    if not count.query_complete or len(count.items) != 1:
        return GaiaDensityEvidence(status="incomplete_count", count_query=count)
    if not matching.query_complete or count.items[0].count < len(matching.items):
        return GaiaDensityEvidence(status="incomplete_matching_cone", count_query=count)
    return GaiaDensityEvidence(
        status="measured", count_query=count,
        sources_per_deg2=count.items[0].count / GAIA_DENSITY_AREA_DEG2,
    )


def ep_name(value: str | None) -> str | None:
    match = re.fullmatch(r"EP\s*(\d{6}[a-z]+)", (value or "").strip(), re.I)
    return "ep" + match[1].lower() if match else None


def is_ned_transient_self(row: Counterpart, observation: Observation) -> bool:
    """Use an explicit EP name or the published detection at this reported position."""
    if row.provenance[0].provider.casefold() != "ned" or (name := ep_name(row.name)) is None:
        return False
    identity = observation.identity
    if name in {ep_name(identity.ep_name), ep_name(identity.wxt_name), ep_name(identity.src_name)}:
        return True
    known = notice_alias(observation)
    loc, radius = observation.localization, observation.localization.reported_radius_arcsec
    if (known is None or name != ep_name(known[0]) or row.localization is None
            or loc.ra is None or loc.dec is None or radius is None or radius.value is None):
        return False
    return separation_arcsec(
        EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000"),
        EquatorialPosition(ra_deg=row.localization.ra_deg, dec_deg=row.localization.dec_deg, frame="ICRS"),
    ) <= radius.value


class TDICScreeningBatch:
    """A per-call view of real candidates, without evaluation truth labels."""

    dataset_id = "authorized-tdic-wxt"
    synthetic = False

    def __init__(self, candidates: list[ScreeningCandidate]):
        self.candidates = {item.candidate_id: item for item in candidates}

    def list_candidates(self) -> list[ScreeningCandidate]:
        return list(self.candidates.values())

    def get_candidate(self, candidate_id: str) -> ScreeningCandidate | None:
        return self.candidates.get(candidate_id)

    def evaluation_cases(self) -> list[EvaluationCase]:
        return []


def number(data: dict[str, JsonValue], key: str) -> float | None:
    raw = data.get(key)
    return float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None


def catalogue_entry(group: Association) -> CounterpartEntry | None:
    """Use the association service's group and representative without merging by proximity."""
    valid = [estimate for estimate in group.measurements if estimate.icrs is not None]
    if not valid:
        return None
    representative = next(
        (item for item in valid if item.source.provenance[0].provider.casefold() == "gaia"),
        valid[0],
    )
    point = representative.icrs
    assert point is not None
    evidence = representative.source.provenance[0]
    catalog_id = evidence.record_id
    gaia = next(
        (item.source.original for item in valid if item.source.provenance[0].provider.casefold() == "gaia"),
        None,
    )
    simbad = next(
        (item.source for item in valid if item.source.provenance[0].provider.casefold() == "simbad"),
        None,
    )
    covariance = representative.catalogue_covariance_arcsec2
    uncertainty = max(covariance[0], covariance[2]) ** 0.5 if covariance else None
    return CounterpartEntry(
        entry_id=f"{evidence.provider}:{catalog_id}",
        catalog=evidence.provider,
        catalog_id=catalog_id,
        ra_deg=point.ra_deg % 360,
        dec_deg=point.dec_deg,
        pos_error_arcsec=uncertainty,
        gaia=GaiaMeasurement(
            g_mag=number(gaia, "phot_g_mean_mag"),
            bp_rp=number(gaia, "bp_rp"),
            parallax_mas=number(gaia, "parallax"),
            parallax_error_mas=number(gaia, "parallax_error"),
            ruwe=number(gaia, "ruwe"),
            ref_epoch_jyear=number(gaia, "ref_epoch"),
            ra_error_mas=number(gaia, "ra_error"),
            dec_error_mas=number(gaia, "dec_error"),
        ) if gaia is not None else None,
        simbad=SimbadClassification(
            main_id=simbad.name,
            object_type=simbad.object_type,
            classifications=sorted(set(simbad.classifications.values())),
        ) if simbad is not None else None,
    )


async def prepare_screening(
    observations: tuple[Observation, ...],
    archives: Investigation,
    resolver: MetadataResolver,
    batch_size: int,
    candidate_ids: list[str] | None,
) -> tuple[
    ScreeningService, dict[str, AssociationResult], dict[str, str],
    dict[str, GaiaDensityEvidence], dict[str, list[Counterpart]],
]:
    requested = set(candidate_ids or [])
    selected: dict[str, Observation] = {}
    for observation in observations:
        candidate_id = observation.identity.id
        if candidate_id and (candidate_ids is None or candidate_id in requested):
            selected.setdefault(candidate_id, observation)
    failures = {key: "not_returned_by_authorized_query" for key in requested - selected.keys()}
    if candidate_ids is not None:
        failures.update({key: "outside_batch_size" for key in list(selected)[batch_size:]})
    associations: dict[str, AssociationResult] = {}
    densities: dict[str, GaiaDensityEvidence] = {}
    excluded: dict[str, list[Counterpart]] = {}

    async def prepare(key: str, observation: Observation) -> ScreeningCandidate | None:
        loc = observation.localization
        radius = loc.reported_radius_arcsec
        if observation.provenance.quarantined or loc.ra is None or loc.dec is None:
            failures[key] = "unusable_wxt_position"
            return None
        if radius is None or radius.value is None or radius.value <= 0:
            failures[key] = "missing_reported_wxt_radius"
            return None
        defaults = resolver.resolve(observation.provenance.context, "WXT", None, {})
        key_confidence = "pos_err_containment_probability"
        metadata = observation.metadata.get(key_confidence)
        if metadata is None or metadata.value is None:
            metadata = defaults[key_confidence]
            observation = observation.model_copy(update={
                "metadata": observation.metadata | {key_confidence: metadata},
            })
        confidence = metadata.value
        adopted = defaults.get("adopted_radius_arcsec")
        search_radius = max(radius.value, float(adopted.value)) if (
            adopted is not None and isinstance(adopted.value, (int, float))
        ) else radius.value
        def exclude(row: Counterpart) -> bool:
            if is_ned_transient_self(row, observation):
                excluded.setdefault(key, []).append(row)
                return True
            return False

        async def count_sources() -> ArchiveQueryResult[CatalogueSourceCount] | None:
            if archives.gaia_screening_count is None or search_radius > density_radius_deg * 3600:
                return None
            return await archives.gaia_screening_count.run(Cone(
                center=EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000"),
                radius=density_radius_deg, unit="deg",
            ))

        # Invert the spherical cap area, with the policy area given in square degrees.
        density_radius_deg = math.degrees(2 * math.asin(
            math.sqrt(GAIA_DENSITY_AREA_DEG2 * (math.pi / 180) ** 2 / (4 * math.pi))
        ))
        association, count = await asyncio.gather(archives.catalogue(
            observation,
            DEFAULT_SEARCH.model_copy(update={
                "radius_override_arcsec": search_radius,
                "rationale": "WXT archive search uses the larger of the reported and adopted radii.",
            }),
            None,
            gaia=archives.gaia_screening,
            exclude=exclude,
        ), count_sources())
        associations[key] = association
        density = density_evidence(count, association.queries[2])
        densities[key] = density
        return ScreeningCandidate(
            candidate_id=key,
            name=observation.identity.ep_name or observation.identity.wxt_name,
            aliases=[value for value in (
                observation.identity.obs_id, observation.identity.source_id,
                observation.identity.so_id,
            ) if value],
            localization=ScreeningLocalization(
                ra_deg=loc.ra % 360,
                dec_deg=loc.dec,
                frame="FK5_J2000",
                radius_arcsec=radius.value,
                confidence=float(confidence) if isinstance(confidence, (int, float))
                and not isinstance(confidence, bool) and 0 < confidence < 1 else None,
            ),
            # obs_time is the observation start, not a transient trigger time.
            field=FieldContext(local_density_per_deg2=density.sources_per_deg2),
            counterparts=[
                entry for group in association.alternatives
                if (entry := catalogue_entry(group)) is not None and entry.gaia is not None
            ],
        )

    candidates = await asyncio.gather(*(
        prepare(key, observation) for key, observation in list(selected.items())[:batch_size]
    ))
    return (
        ScreeningService(TDICScreeningBatch([item for item in candidates if item is not None])),
        associations,
        failures,
        densities,
        excluded,
    )

