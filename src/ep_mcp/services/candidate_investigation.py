"""Investigate one processed EP target and retain a reproducible evidence dossier."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from typing import Literal

from pydantic import AwareDatetime, Field

from ep_mcp.adapters.ep import AmbiguousCandidateID, EPProvider, InvalidCandidateID
from ep_mcp.models import EnergyBand, Record
from ep_mcp.models.archive import Cone, EquatorialPosition
from ep_mcp.models.remote_archive import ArchiveLookup
from ep_mcp.services.remote_archive import lookup
from ep_mcp.models.observation import Observation, SourceContext, SourceObservation
from ep_mcp.services.assessment import (
    AssessmentEvidence,
    CandidateDossier,
    build_dossier,
    observation_band,
)
from ep_mcp.services.association import (
    AssociationResult,
    BackgroundDensity,
    SearchPolicy,
)
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.history import (
    CounterpartHistory,
    HistoricalInvestigation,
    assemble_history,
    group_history,
)
from ep_mcp.services.investigation import (
    Investigation,
    EventSearch,
    observation_event,
    observation_region,
)
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize

DEFAULT_SEARCH = SearchPolicy(
    frame="FK5_J2000", rationale="Resolved EP localization radius."
)


class InvestigationInputError(ValueError):
    """A user-facing investigation request error."""


class InvestigationExecution(Record):
    started_at: AwareDatetime
    elapsed_seconds: float = Field(ge=0)
    target_source: Literal[
        "provider_snapshot", "supplied_observation", "supplied_position"
    ]


@dataclass(frozen=True)
class CandidateInvestigation:
    dossier: CandidateDossier
    execution: InvestigationExecution


@dataclass(frozen=True)
class CandidateInvestigationService:
    ep: EPProvider
    resolver: MetadataResolver
    archives: Investigation
    fixture_archives: bool = False

    def get_candidate(self, candidate_id: str) -> Observation | None:
        try:
            return self.ep.get_candidate(candidate_id)
        except AmbiguousCandidateID as exc:
            raise InvestigationInputError(
                "Candidate ID is ambiguous in this snapshot. Select a narrower snapshot."
            ) from exc
        except InvalidCandidateID as exc:
            raise InvestigationInputError(str(exc)) from exc

    def resolve_target(
        self,
        *,
        candidate_id: str | None = None,
        observation: Observation | None = None,
        position: EquatorialPosition | None = None,
        search: SearchPolicy | None = None,
    ) -> tuple[Observation | None, SearchPolicy]:
        """Retrieve a canonical provider record or normalize an attributed position."""
        if (
            sum(target is not None for target in (candidate_id, observation, position))
            != 1
        ):
            raise InvestigationInputError(
                "Supply one candidate_id, observation or position."
            )
        search = search or DEFAULT_SEARCH
        if candidate_id is not None:
            return self.get_candidate(candidate_id), search
        if observation is not None:
            return observation, search
        assert position is not None
        if search.radius_override_arcsec is None or search.frame != position.frame:
            raise InvestigationInputError(
                "An explicit position requires a radius and matching search frame."
            )
        target = normalize(
            SourceObservation(ra=position.ra_deg, dec=position.dec_deg),
            SourceContext(
                origin="Caller-supplied position",
                release="user-input",
                serializer="unknown",
                retrieved_at=datetime.now(UTC),
                synthetic=False,
            ),
            self.resolver,
        )
        reference = target.metadata["coordinate_reference"]
        target.metadata["coordinate_reference"] = reference.model_copy(
            update={
                "value": position.frame,
                "status": "confirmed",
                "evidence": "Caller-supplied position.frame",
            }
        )
        return target, search

    async def investigate(
        self,
        *,
        candidate_id: str | None = None,
        observation: Observation | None = None,
        position: EquatorialPosition | None = None,
        search: SearchPolicy | None = None,
        background: BackgroundDensity | None = None,
        gcn: EventSearch | None = None,
        history_counterpart_id: str | None = None,
        allwise_radius_arcsec: float = 3.0,
        evidence: AssessmentEvidence | None = None,
    ) -> CandidateInvestigation | None:
        """Retrieve, query, assess, and capture the scientific inputs and outputs."""
        started_at, start = datetime.now(UTC), perf_counter()
        target, search = self.resolve_target(
            candidate_id=candidate_id,
            observation=observation,
            position=position,
            search=search,
        )
        if target is None:
            return None
        band = observation_band(target)
        gcn = (
            gcn
            if gcn is not None
            else observation_event(target, fixture=self.fixture_archives)
        )
        blocker = _spatial_blocker(target, search)
        allwise = None
        if blocker is None:
            region = validated_region(target, search)
            core = asyncio.gather(
                self.archives.catalogue(target, search, background),
                self.archives.history(region, None, band),
                self.archives.event_context(gcn),
            )
            if self.archives.public_live:
                (association, history, events), allwise = await asyncio.gather(
                    core,
                    lookup(
                        ArchiveLookup(
                            dataset="allwise",
                            position=region.center,
                            radius_arcsec=region.radius,
                        ),
                        self.archives,
                    ),
                )
            else:
                association, history, events = await core
        else:
            association, history = self._skip_spatial(
                target, search, background, band, blocker
            )
            events = await self.archives.event_context(gcn)
        counterpart_history = (
            await self._counterpart_history(association, history_counterpart_id)
            if history_counterpart_id is not None
            else None
        )
        dossier = build_dossier(
            association,
            allwise=allwise,
            allwise_radius_arcsec=allwise_radius_arcsec,
            history=history,
            gcn_queries=[events],
            evidence=evidence,
            counterpart_history=counterpart_history,
            workflow_version="ep-investigation-v1",
        )
        return CandidateInvestigation(
            dossier=dossier,
            execution=InvestigationExecution(
                started_at=started_at,
                elapsed_seconds=perf_counter() - start,
                target_source=(
                    "provider_snapshot"
                    if candidate_id is not None
                    else "supplied_observation"
                    if observation is not None
                    else "supplied_position"
                ),
            ),
        )

    def _skip_spatial(
        self,
        observation: Observation,
        search: SearchPolicy,
        background: BackgroundDensity | None,
        band: EnergyBand | None,
        reason: str,
    ) -> tuple[AssociationResult, HistoricalInvestigation]:
        archives = self.archives
        association = AssociationResult(
            observation=observation,
            search=search,
            region=None,
            epoch_tcb_jyear=None,
            ep_sigma_arcsec=None,
            background=background,
            alternatives=[],
            status="incomplete_search",
            queries=[
                catalogue.call.skipped({}, "not_queried", reason)
                for catalogue in (archives.simbad, archives.ned, archives.gaia)
            ],
        )
        history = assemble_history(
            None,
            [
                *(call.skipped({}, "not_queried", reason) for call in archives.limits),
                *(call.skipped({}, "not_queried", reason) for call in archives.surveys),
            ],
            [archives.coverage.skipped({}, "not_queried", reason)],
            band,
        )
        return association, history

    async def _counterpart_history(
        self,
        association: AssociationResult,
        identifier: str,
    ) -> CounterpartHistory:
        groups = [
            group
            for group in association.alternatives
            if identifier in group.identifiers
        ]
        if len(groups) != 1:
            return CounterpartHistory(
                identifier=identifier,
                warning="The requested history target did not identify one unique returned counterpart.",
            )
        direction = groups[0].measurements[0].icrs
        if direction is None or association.region is None:
            return CounterpartHistory(
                identifier=identifier,
                warning="The requested counterpart has no usable position for historical point queries.",
            )
        if separation_arcsec(association.region.center, direction) <= 1e-6:
            return CounterpartHistory(
                identifier=identifier,
                position=direction,
                reused_candidate_center=True,
            )
        measurements = await self.archives.point_history(direction)
        return CounterpartHistory(
            identifier=identifier,
            position=direction,
            measurements=measurements,
            groups=group_history(measurements),
        )


def _spatial_blocker(observation: Observation, search: SearchPolicy) -> str | None:
    loc = observation.localization
    if observation.provenance.quarantined or loc.ra is None or loc.dec is None:
        return "Processed EP position is missing or quarantined."
    if not search.radius_override_arcsec and not (
        loc.radius_arcsec and loc.radius_arcsec.value
    ):
        return "EP localization uncertainty is missing; supply an attributed search radius."
    return None


def validated_region(observation: Observation, search: SearchPolicy) -> Cone:
    try:
        return observation_region(observation, search)
    except ValueError as exc:
        raise InvestigationInputError(
            "Use a valid EP position and a positive search radius including padding of at most 3600 arcsec."
        ) from exc
