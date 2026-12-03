"""Thin MCP operations for processed EP snapshots and the investigation service."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import islice
from typing import Generic, Literal

from ep_mcp.adapters.ep import AmbiguousCandidateID, EPProvider
from ep_mcp.models.archive import Cone, EventRecord, XRayMeasurement
from ep_mcp.models.observation import Observation, SourceContext, SourceObservation
from ep_mcp.repositories.results import ResultStore
from ep_mcp.services.assessment import CandidateDossier, build_dossier
from ep_mcp.services.association import AssociationResult, SearchPolicy
from ep_mcp.services.history import HistoricalInvestigation
from ep_mcp.services.investigation import (
    Investigation,
    observation_event,
    observation_region,
)
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize
from ep_mcp.tools.schemas import (
    ArchiveBatch,
    ArchiveOutcome,
    AssessmentInput,
    AssessmentResult,
    AssociationInput,
    CandidateInput,
    CandidateListInput,
    CandidatePage,
    CandidateSummary,
    DossierSummary,
    GcnInput,
    HistoryInput,
    ReplyStatus,
    ResultT,
    VetInput,
    XRayInput,
    archive_outcomes,
)

DEFAULT_SEARCH = SearchPolicy(
    frame="FK5_J2000", rationale="Resolved EP localization radius."
)


class InvalidInput(ValueError):
    """A user-facing validation error with a fixed message."""


@dataclass
class Payload(Generic[ResultT]):
    result: ResultT | None
    status: ReplyStatus | None = None
    outcomes: list[ArchiveOutcome] = field(default_factory=list)
    details: CandidateDossier | None = None
    synthetic: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Operations:
    ep: EPProvider
    resolver: MetadataResolver
    archives: Investigation
    results: ResultStore
    fixture_archives: bool

    async def list_candidates(self, args: CandidateListInput) -> Payload[CandidatePage]:
        start = int(args.cursor or "0")
        candidates = self.ep.list_candidates()
        if args.window:
            window = args.window
            candidates = (
                row
                for row in candidates
                if row.timing.obs_time
                and window.start <= row.timing.obs_time <= window.end
            )
        batch = list(islice(candidates, start, start + args.limit + 1))
        page = CandidatePage(
            items=[
                CandidateSummary.from_observation(row) for row in batch[: args.limit]
            ],
            next_cursor=str(start + args.limit) if len(batch) > args.limit else None,
        )
        return Payload(page, status="ok" if page.items else "empty")

    def _get(self, candidate_id: str) -> Observation | None:
        try:
            return self.ep.get_candidate(candidate_id)
        except AmbiguousCandidateID as exc:
            raise InvalidInput(
                "Candidate ID is ambiguous in this export. Select a narrower export."
            ) from exc

    async def get_candidate(self, args: CandidateInput) -> Payload[Observation]:
        observation = self._get(args.candidate_id)
        return Payload(observation, status="ok" if observation else "empty")

    def _target(
        self, args: AssociationInput
    ) -> tuple[Observation | None, SearchPolicy]:
        search = args.search or DEFAULT_SEARCH
        if args.candidate_id is not None:
            return self._get(args.candidate_id), search
        if args.observation is not None:
            return args.observation, search
        assert (
            args.position is not None
        )  # AssociationInput requires exactly one target.
        return normalize(
            SourceObservation(ra=args.position.ra_deg, dec=args.position.dec_deg),
            SourceContext(
                origin="MCP caller-supplied position",
                release="user-input",
                serializer="unknown",
                retrieved_at=datetime.now(UTC),
                synthetic=False,
            ),
            self.resolver,
        ), search

    @staticmethod
    def _region(observation: Observation, search: SearchPolicy) -> Cone:
        try:
            return observation_region(observation, search)
        except ValueError as exc:
            raise InvalidInput(
                "Use a valid EP position and a positive search radius including padding of at most 3600 arcsec."
            ) from exc

    async def catalogue(self, args: AssociationInput) -> Payload[AssociationResult]:
        observation, search = self._target(args)
        if observation is None:
            return Payload(None, status="empty")
        self._region(observation, search)
        result = await self.archives.catalogue(observation, search, args.background)
        return Payload(
            result,
            outcomes=archive_outcomes(result.queries),
            synthetic=observation.provenance.context.synthetic,
        )

    async def xray(self, args: XRayInput) -> Payload[ArchiveBatch[XRayMeasurement]]:
        queries = await self.archives.xray(
            Cone(center=args.position, radius=args.radius_arcsec, unit="arcsec")
        )
        return Payload(
            ArchiveBatch[XRayMeasurement](queries=queries),
            outcomes=archive_outcomes(queries),
        )

    async def history(self, args: HistoryInput) -> Payload[HistoricalInvestigation]:
        region = Cone(center=args.position, radius=args.radius_arcsec, unit="arcsec")
        result = await self.archives.history(region, args.window, args.target_band)
        return Payload(
            result,
            outcomes=[
                *archive_outcomes(result.measurements),
                *archive_outcomes(result.coverage),
            ],
        )

    async def gcn(self, args: GcnInput) -> Payload[ArchiveBatch[EventRecord]]:
        query = await self.archives.gcn.run(args)
        return Payload(
            ArchiveBatch[EventRecord](queries=[query]),
            outcomes=archive_outcomes([query]),
        )

    async def vet(self, args: VetInput) -> Payload[DossierSummary]:
        observation, search = self._target(args)
        if observation is None:
            return Payload(None, status="empty")
        region = self._region(observation, search)
        dossier = await self.archives.vet(
            observation,
            search,
            args.background,
            region=region,
            context=args.gcn
            or observation_event(observation, fixture=self.fixture_archives),
        )
        outcomes = archive_outcomes(dossier.association.queries)
        outcomes.extend(archive_outcomes(dossier.gcn_queries))
        if dossier.history:
            outcomes.extend(archive_outcomes(dossier.history.measurements))
            outcomes.extend(archive_outcomes(dossier.history.coverage))
        return Payload(
            DossierSummary.from_dossier(dossier),
            details=dossier,
            outcomes=outcomes,
            synthetic=observation.provenance.context.synthetic,
        )

    async def _assessment(
        self,
        args: AssessmentInput,
        hypothesis_name: Literal["stellar_flare", "agn_activity"],
    ) -> Payload[AssessmentResult]:
        observation = self._get(args.candidate_id)
        if observation is None:
            return Payload(None, status="empty")
        if args.snapshot_id:
            snapshot = self.results.read(args.snapshot_id)
            if snapshot is None:
                raise InvalidInput(
                    "The snapshot is unavailable in this connection. Run vet_ep_candidate again."
                )
            try:
                dossier = CandidateDossier.model_validate_json(snapshot)
            except ValueError as exc:
                raise InvalidInput("Select a snapshot from vet_ep_candidate.") from exc
            if (
                dossier.association.observation.provenance.evidence_id
                != observation.provenance.evidence_id
            ):
                raise InvalidInput("The snapshot belongs to a different candidate.")
        else:
            search = args.search or DEFAULT_SEARCH
            self._region(observation, search)
            dossier = build_dossier(
                await self.archives.catalogue(observation, search, None)
            )

        outcomes = archive_outcomes(dossier.association.queries)
        matches = [
            hypothesis
            for hypothesis in dossier.hypotheses
            if hypothesis.name == hypothesis_name
            and args.counterpart_id in hypothesis.identifiers
        ]
        if len(matches) > 1:
            raise InvalidInput(
                "The identifier matches multiple counterpart groups. Select a distinct catalogue identifier."
            )
        if not matches:
            return Payload(
                None,
                outcomes=outcomes,
                warnings=["No counterpart with that identifier was returned."],
            )
        return Payload(
            AssessmentResult(
                policy=dossier.policy,
                observation=observation,
                flux_band=dossier.flux_band,
                hypothesis=matches[0],
                association_assumptions=dossier.association.assumptions,
                limitations=dossier.limitations,
            ),
            outcomes=outcomes,
            synthetic=observation.provenance.context.synthetic,
        )

    async def stellar(self, args: AssessmentInput) -> Payload[AssessmentResult]:
        return await self._assessment(args, "stellar_flare")

    async def agn(self, args: AssessmentInput) -> Payload[AssessmentResult]:
        return await self._assessment(args, "agn_activity")
