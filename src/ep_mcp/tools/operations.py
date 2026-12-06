"""Thin MCP operations for processed EP snapshots and the investigation service."""

from dataclasses import dataclass, field
from itertools import islice
from typing import Generic, Literal

from ep_mcp.models.archive import Cone, EventRecord, XRayMeasurement
from ep_mcp.models.ep_api import EPCapabilities
from ep_mcp.models.measurement_report import (
    CandidateSource,
    EPMeasurementValidationReport,
)
from ep_mcp.models.observation import Observation
from ep_mcp.repositories.results import ResultStore
from ep_mcp.services.assessment import CandidateDossier, build_dossier
from ep_mcp.services.association import AssociationResult
from ep_mcp.services.candidate_investigation import (
    DEFAULT_SEARCH,
    CandidateInvestigationService,
    InvestigationInputError,
    validated_region,
)
from ep_mcp.services.history import HistoricalInvestigation
from ep_mcp.services.measurement_report import validate_ep_measurements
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
    MeasurementValidationInput,
    MeasurementValidationSummary,
    ReplyStatus,
    ResultT,
    VetInput,
    XRayInput,
    archive_outcomes,
)


@dataclass
class Payload(Generic[ResultT]):
    result: ResultT | None
    status: ReplyStatus | None = None
    outcomes: list[ArchiveOutcome] = field(default_factory=list)
    details: CandidateDossier | EPMeasurementValidationReport | None = None
    synthetic: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Operations:
    investigation: CandidateInvestigationService
    results: ResultStore

    async def list_candidates(self, args: CandidateListInput) -> Payload[CandidatePage]:
        start = int(args.cursor or "0")
        candidates = self.investigation.ep.list_candidates()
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

    async def get_candidate(self, args: CandidateInput) -> Payload[Observation]:
        observation = self.investigation.get_candidate(args.candidate_id)
        return Payload(observation, status="ok" if observation else "empty")

    async def measurement_report(
        self,
        args: MeasurementValidationInput,
        capabilities: EPCapabilities,
        source: CandidateSource,
    ) -> Payload[MeasurementValidationSummary]:
        observation = (
            self.investigation.get_candidate(args.candidate_id)
            if args.candidate_id is not None
            else args.observation
        )
        report = await validate_ep_measurements(
            observation,
            candidate_id=args.candidate_id,
            candidate_source=source,
            capabilities=capabilities,
            check_availability=args.check_availability,
        )
        return Payload(
            MeasurementValidationSummary(
                candidate_id=report.candidate_id,
                outcome=report.outcome,
                report_sha256=report.sha256(),
            ),
            status="partial",
            warnings=[
                "No candidate record was available for the requested ID in this source."
            ] if observation is None else [],
            details=report,
            synthetic=report.synthetic is True,
        )

    async def catalogue(self, args: AssociationInput) -> Payload[AssociationResult]:
        observation, search = self.investigation.resolve_target(
            candidate_id=args.candidate_id,
            observation=args.observation,
            position=args.position,
            search=args.search,
        )
        if observation is None:
            return Payload(None, status="empty")
        validated_region(observation, search)
        result = await self.investigation.archives.catalogue(
            observation, search, args.background
        )
        return Payload(
            result,
            outcomes=archive_outcomes(result.queries),
            synthetic=observation.provenance.context.synthetic,
        )

    async def xray(self, args: XRayInput) -> Payload[ArchiveBatch[XRayMeasurement]]:
        queries = await self.investigation.archives.xray(
            Cone(center=args.position, radius=args.radius_arcsec, unit="arcsec")
        )
        return Payload(
            ArchiveBatch[XRayMeasurement](queries=queries),
            outcomes=archive_outcomes(queries),
        )

    async def history(self, args: HistoryInput) -> Payload[HistoricalInvestigation]:
        region = Cone(center=args.position, radius=args.radius_arcsec, unit="arcsec")
        result = await self.investigation.archives.history(
            region, args.window, args.target_band
        )
        return Payload(
            result,
            outcomes=[
                *archive_outcomes(result.measurements),
                *archive_outcomes(result.coverage),
            ],
        )

    async def gcn(self, args: GcnInput) -> Payload[ArchiveBatch[EventRecord]]:
        query = await self.investigation.archives.gcn.run(args)
        return Payload(
            ArchiveBatch[EventRecord](queries=[query]),
            outcomes=archive_outcomes([query]),
        )

    async def vet(self, args: VetInput) -> Payload[DossierSummary]:
        run = await self.investigation.investigate(
            candidate_id=args.candidate_id,
            observation=args.observation,
            position=args.position,
            search=args.search,
            background=args.background,
            gcn=args.gcn,
            history_counterpart_id=args.history_counterpart_id,
        )
        if run is None:
            return Payload(None, status="empty")
        dossier = run.dossier
        outcomes = archive_outcomes(dossier.association.queries)
        outcomes.extend(archive_outcomes(dossier.gcn_queries))
        if dossier.history:
            outcomes.extend(archive_outcomes(dossier.history.measurements))
            outcomes.extend(archive_outcomes(dossier.history.coverage))
        if dossier.counterpart_history:
            outcomes.extend(archive_outcomes(dossier.counterpart_history.measurements))
        incomplete = dossier.association.region is None or bool(
            dossier.counterpart_history and dossier.counterpart_history.warning
        )
        return Payload(
            DossierSummary.from_investigation(run),
            status=(
                "partial"
                if incomplete
                else "ok"
                if all(outcome.query_complete for outcome in outcomes)
                else None
            ),
            details=dossier,
            outcomes=outcomes,
            synthetic=dossier.association.observation.provenance.context.synthetic,
        )

    async def _assessment(
        self,
        args: AssessmentInput,
        hypothesis_name: Literal["stellar_flare", "agn_activity"],
    ) -> Payload[AssessmentResult]:
        observation = self.investigation.get_candidate(args.candidate_id)
        if observation is None:
            return Payload(None, status="empty")
        if args.snapshot_id:
            snapshot = self.results.read(args.snapshot_id)
            if snapshot is None:
                raise InvestigationInputError(
                    "The snapshot is unavailable in this connection. Run vet_ep_candidate again."
                )
            try:
                dossier = CandidateDossier.model_validate_json(snapshot)
            except ValueError as exc:
                raise InvestigationInputError(
                    "Select a snapshot from vet_ep_candidate."
                ) from exc
            if (
                dossier.association.observation.provenance.evidence_id
                != observation.provenance.evidence_id
            ):
                raise InvestigationInputError(
                    "The snapshot belongs to a different candidate."
                )
        else:
            search = args.search or DEFAULT_SEARCH
            validated_region(observation, search)
            dossier = build_dossier(
                await self.investigation.archives.catalogue(observation, search, None)
            )

        outcomes = archive_outcomes(dossier.association.queries)
        matches = [
            hypothesis
            for hypothesis in dossier.hypotheses
            if hypothesis.name == hypothesis_name
        ]
        exact = [item for item in matches if args.counterpart_id in item.identifiers]
        matches = exact or [
            item for item in matches
            if any(
                identifier.split("/", 2)[2:] == [args.counterpart_id]
                for identifier in item.identifiers
            )
        ]
        if len(matches) > 1:
            raise InvestigationInputError(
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
