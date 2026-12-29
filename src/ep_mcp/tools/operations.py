"""Thin MCP operations for processed EP snapshots and the investigation service."""

from dataclasses import dataclass, field
from itertools import islice
from typing import Generic, Literal, TypeVar

from ep_mcp.adapters.ep_coverage import EPCoverageProvider
from ep_mcp.adapters.ep_observations import FXTObservationProvider, WXTNavigationProvider
from ep_mcp.adapters.epsa import EPSAProvider, ROW_LIMIT
from ep_mcp.adapters.live_ep import LiveEPError, LiveEPProvider
from ep_mcp.adapters.wxt_notices import WxtNoticeSnapshot
from ep_mcp.adapters.ep_observations import LiveFXTObservationProvider
from ep_mcp.models.tdic import TDICEvidence
from ep_mcp.services.tdic_context import collect_context
from ep_mcp.models import Record
from ep_mcp.models.archive import Cone, EventRecord, XRayMeasurement
from ep_mcp.models.ep_alerts_plans import (
    EPAlertLookup,
    EPAlertLookupResult,
    EPAlertSearch,
    EPAlertUnavailable,
)
from ep_mcp.models.ep_api import (
    EPCapabilities,
    LiveEPAvailability,
    ProductManifestLookup,
    ProductReferenceQuery,
)
from ep_mcp.models.ep_coverage import CoverageLookup, CoverageQuery
from ep_mcp.models.ep_observations import (
    FXTSearchQuery,
    FXTSearchResult,
    ObservationDetailQuery,
    ObservationDetailResult,
    ObservationStatus,
)
from ep_mcp.models.epsa import EPSALookup
from ep_mcp.models.measurement_report import (
    CandidateSource,
    EPMeasurementValidationReport,
)
from ep_mcp.models.observation import Observation
from ep_mcp.models.screening import ScreeningReport, ScreeningResult
from ep_mcp.repositories.results import ResultStore
from ep_mcp.services.assessment import CandidateDossier, build_dossier
from ep_mcp.services.association import AssociationResult
from ep_mcp.services.candidate_investigation import (
    DEFAULT_SEARCH,
    CandidateInvestigationService,
    InvestigationInputError,
    validated_region,
)
from ep_mcp.services.data_inventory import InventoryQuery, InventoryResult, inventory
from ep_mcp.services.ep_alerts import EPAlertLookupService
from ep_mcp.models.remote_archive import ArchiveLookup, ArchiveEvidence
from ep_mcp.services.remote_archive import lookup
from ep_mcp.services.ep_observations import search_public_fxt_coverage
from ep_mcp.services.history import HistoricalInvestigation
from ep_mcp.services.measurement_report import validate_ep_measurements
from ep_mcp.services.product_manifest import ProductManifestService
from ep_mcp.services.screening import ScreeningInputError, ScreeningService
from ep_mcp.services.tdic_screening import TDICScreeningResult, prepare_screening
from ep_mcp.tools.schemas import (
    ArchiveBatch,
    ArchiveOutcome,
    AssessmentInput,
    AssessmentResult,
    AssociationInput,
    CandidateDiscoveryInput,
    CandidateDiscoveryResult,
    CandidateInput,
    CandidateListInput,
    CandidatePage,
    CandidateSummary,
    DossierSummary,
    EPInventoryInput,
    EPObservationInput,
    EPProductInput,
    FXTSearchInput,
    GcnInput,
    HistoryInput,
    MeasurementValidationInput,
    MeasurementValidationSummary,
    ReplyStatus,
    ScreenInput,
    TransientCandidateSummary,
    VetInput,
    XRayInput,
    archive_outcomes,
)

PayloadT = TypeVar("PayloadT", bound=Record, covariant=True)


@dataclass
class Payload(Generic[PayloadT]):
    result: PayloadT | None
    status: ReplyStatus | None = None
    outcomes: list[ArchiveOutcome] = field(default_factory=list)
    details: CandidateDossier | EPMeasurementValidationReport | ScreeningResult | None = None
    synthetic: bool | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Operations:
    investigation: CandidateInvestigationService
    results: ResultStore
    ep_coverage: EPCoverageProvider
    product_manifests: ProductManifestService
    wxt_navigation: WXTNavigationProvider
    fxt_observations: FXTObservationProvider | None
    fxt_unavailable: ObservationStatus
    epsa: EPSAProvider
    candidate_discovery: LiveEPProvider | None = None
    candidate_discovery_state: LiveEPAvailability = "disabled"
    alert_lookup: EPAlertLookupService = field(default_factory=EPAlertLookupService)
    screening: ScreeningService | None = None
    tdic_fxt: LiveFXTObservationProvider | None = None
    wxt_notices: WxtNoticeSnapshot | None = None

    @staticmethod
    def _coverage_warnings(lookup: CoverageLookup) -> list[str]:
        warnings = [lookup.detail] if lookup.detail else []
        page = lookup.coverage
        if page is None:
            return warnings
        warnings.extend(page.warnings)
        if page.missing_geometry_count:
            warnings.append(
                f"EP TDIC lacked detector geometry for {page.missing_geometry_count} records."
            )
        elif not page.result_complete:
            warnings.append("EP TDIC reported incomplete coverage results for the requested point and window.")
        if page.page.has_more:
            warnings.append("EP TDIC has more coverage rows. Continue with the returned next_cursor.")
        if page.coverage_status == "unknown":
            warnings.append("EP TDIC reports unknown coverage at the requested point.")
        return warnings

    @staticmethod
    def _epsa_reply(
        lookup: EPSALookup, scope: str | None = None
    ) -> Payload[EPSALookup]:
        warnings = []
        if lookup.detail:
            warnings.append(lookup.detail)
        if scope:
            warnings.append(scope)
            if lookup.status == "ok":
                lookup.status = "partial"
        if lookup.next_offset is not None:
            warnings.append("ESA EPSA has more product metadata. Continue in inventory with next_offset.")
        elif lookup.truncated:
            warnings.append("ESA EPSA product metadata were truncated at the requested row limit.")
        return Payload(
            lookup, status=lookup.status, synthetic=lookup.synthetic, warnings=warnings
        )

    async def query_fxt(
        self, args: FXTSearchInput
    ) -> Payload[FXTSearchResult | EPSALookup]:
        if args.backend == "ep_openapi":
            return await self.search_fxt(args)
        if args.position is None or args.window is not None:
            return self._epsa_reply(
                EPSALookup(
                    status="invalid_input",
                    detail="EPSA FXT search takes a sky position and optional radius. "
                    "Use EP OpenAPI for source_id or time-window coverage.",
                )
            )
        lookup = await self.epsa.search(
            position=args.position,
            radius_arcsec=args.radius_arcsec or 60,
            instrument="FXT",
            limit=min(args.limit or 25, ROW_LIMIT),
        )
        return self._epsa_reply(lookup)

    async def query_observation(
        self, args: EPObservationInput
    ) -> Payload[ObservationDetailResult | EPSALookup]:
        exact_obsid_lookup = (
            args.obs_id is not None
            and args.detnam is None
            and "backend" not in args.model_fields_set
        )
        if args.backend == "ep_openapi" and not exact_obsid_lookup:
            return await self.observation_detail(args)
        if args.obs_id is None:
            return self._epsa_reply(
                EPSALookup(
                    status="invalid_input",
                    detail="EPSA takes obs_id. Use EP OpenAPI for SO detail.",
                )
            )
        lookup = await self.epsa.search(obs_id=args.obs_id, instrument=args.instrument)
        scope = (
            "ESA EPSA identifies observations and products by ObsID. For FXT detector/version "
            "selectors, use get_ep_products action='inventory' with query.obs_id and instrument='FXT'. "
            "For WXT, use the matching ObsID and CMOS detector from check_ep_coverage, "
            "then request the version map with get_ep_observation."
        )
        reply = self._epsa_reply(lookup, scope if args.detnam else None)
        if not args.detnam:
            reply.warnings.append(scope)
        return reply

    async def query_inventory(
        self, args: EPInventoryInput
    ) -> Payload[InventoryResult | EPSALookup]:
        if args.backend == "ep_openapi":
            return await self.data_inventory(args)
        if args.detnam is not None or args.version is not None:
            return self._epsa_reply(EPSALookup(
                status="invalid_input",
                detail="Use EP OpenAPI inventory for exact detector and selection version filters.",
            ))
        lookup = await self.epsa.search(
            obs_id=args.obs_id, target_name=args.target_name, instrument=args.instrument,
            offset=args.offset, limit=8,
        )
        return self._epsa_reply(lookup)

    async def query_product(
        self, args: EPProductInput
    ) -> Payload[ProductManifestLookup | EPSALookup]:
        if args.backend == "ep_openapi":
            return await self.product_reference(args)
        if args.cursor is not None:
            return self._epsa_reply(
                EPSALookup(
                    status="invalid_input",
                    detail="Use the inventory tool to paginate EPSA metadata by offset.",
                )
            )
        # These types appear verbatim in the EPSA ObsCore documentation.
        code = args.product_type.lower() if args.product_type is not None else None
        native_type = code if code in {"arf", "img", "lc", "pds", "pha", "rmf"} else None
        scope = None
        if args.detnam or args.version or args.level is not None or (code and native_type is None):
            scope = (
                "EPSA results use the ObsID, instrument and supported ObsCore product types. "
                "Use EP OpenAPI for exact detector, level and version selections."
            )
        lookup = await self.epsa.search(
            obs_id=args.obs_id,
            instrument=args.instrument,
            product_type=native_type,
            limit=args.page_size,
        )
        return self._epsa_reply(lookup, scope)

    async def ep_alerts(
        self, args: EPAlertSearch
    ) -> Payload[EPAlertUnavailable | ArchiveBatch[EventRecord]]:
        if self.wxt_notices is None:
            return Payload(
                EPAlertUnavailable(),
                status="unavailable",
                warnings=[
                    "This deployment has no public WXT Notice capture. "
                    "Use get_ep_alerts with name for GCN/ATel publications, or search_gcn_context "
                    "with name or window for GCN Circulars. These tools search publications and "
                    "cannot reproduce the WXT Notice cone or significance filters."
                ],
            )
        page = await self.wxt_notices.search_events(
            args.window, cone=args.cone, significance=args.significance,
        )
        state = page.outcome.status
        return Payload(
            ArchiveBatch[EventRecord](queries=[page]),
            status=state if state in ("ok", "empty", "partial", "invalid_input") else "unavailable",
            warnings=["Results cover the configured capture only.", *page.warnings],
            outcomes=archive_outcomes([page]),
            synthetic=self.wxt_notices.synthetic,
        )

    async def get_ep_alerts(self, args: EPAlertLookup) -> Payload[EPAlertLookupResult]:
        result = await self.alert_lookup.lookup(args)
        statuses = {source.status for source in result.sources}
        status: ReplyStatus
        if statuses == {"invalid_input"}:
            status = "invalid_input"
        elif statuses <= {"unsupported", "unavailable", "invalid_input"}:
            status = "unavailable"
        elif statuses <= {"ok", "empty"}:
            status = "ok" if "ok" in statuses else "empty"
        else:
            status = "partial"
        warnings = [
            f"{source.source}: {source.status}. "
            + ("Continue with its next_cursor. " if source.next_cursor is not None else "")
            + (source.detail or "")
            for source in result.sources
            if source.status not in ("ok", "empty") or source.next_cursor is not None
        ]
        return Payload(result, status=status, synthetic=False, warnings=warnings)

    async def discover_candidates(
        self, args: CandidateDiscoveryInput
    ) -> Payload[CandidateDiscoveryResult]:
        if self.candidate_discovery is None:
            return Payload(
                CandidateDiscoveryResult(
                    query=args, access_state=self.candidate_discovery_state
                ),
                status="unavailable",
                synthetic=False,
                warnings=[
                    "Require Credentials. WXT discovery requires live candidate discovery and a locally configured "
                    "API-eligible TDIC token with WXT_ACCESS or TA_TOOLS."
                ],
            )
        batch = await self.candidate_discovery.search_candidates(args)
        items = [
            TransientCandidateSummary.from_observation(obs)
            for obs in batch.observations
        ]
        upstream_count = len(items)
        if args.review_type is not None:
            items = [
                item for item in items
                if item.quick_tool_fields.get("type") == args.review_type
            ]
        quarantined = sum(item.quarantined for item in items)
        missing_time = sum(item.observed_at is None for item in items)
        warnings = []
        if quarantined:
            warnings.append("Some candidate rows are quarantined by the metadata normalizer.")
        if missing_time:
            warnings.append("Some candidate rows lack a usable observation start time.")
        status: ReplyStatus
        if warnings:
            status = "partial"
        else:
            status = "ok" if items else "empty"
        return Payload(
            CandidateDiscoveryResult(
                query=args,
                access_state="available",
                access_scope="authorized",
                release=batch.context.release,
                synthetic=batch.context.synthetic,
                upstream_status=200,
                truncated=False,
                submitted_cone=batch.submitted_cone,
                provenance=batch.provenance,
                upstream_count=upstream_count,
                returned_count=len(items),
                quarantined_count=quarantined,
                missing_time_count=missing_time,
                items=items,
            ),
            status=status,
            synthetic=batch.context.synthetic,
            warnings=warnings,
        )

    async def search_fxt(self, args: FXTSearchQuery) -> Payload[FXTSearchResult]:
        if args.window is not None:
            return self.fxt_reply(await search_public_fxt_coverage(args, self.ep_coverage))
        if self.fxt_observations is not None:
            return self.fxt_reply(await self.fxt_observations.search(args))
        return self.fxt_reply(
            FXTSearchResult(
                query=args,
                branch=args.branch,
                source="live",
                access_scope=None,
                synthetic=False,
                status=self.fxt_unavailable,
                detail=(
                    "Require Credentials. Live FXT search requires a locally configured API-eligible TDIC token "
                    "with FXT_ACCESS or FXT_VIEW."
                ),
            )
        )

    @staticmethod
    def fxt_reply(lookup: FXTSearchResult) -> Payload[FXTSearchResult]:
        page = lookup.observations
        status: ReplyStatus
        warnings = [lookup.detail] if lookup.detail else []
        if page is not None:
            status = "partial" if page.truncated or page.unclassified_records else "ok" if page.count else "empty"
            if page.truncated:
                warnings.append("TDIC returned a limited subset of FXT observations. Increase limit to request more.")
            if page.unclassified_records:
                warnings.append(
                    f"TDIC returned {len(page.unclassified_records)} FXT records without a verified record type."
                )
        elif lookup.coverage is not None:
            warnings.extend(Operations._coverage_warnings(lookup.coverage))
            status = Operations._coverage_status(lookup.coverage)
        else:
            status = "empty" if lookup.status == "not_found" else "unavailable"
        return Payload(lookup, status=status, synthetic=lookup.synthetic, warnings=warnings)

    async def observation_detail(
        self, args: ObservationDetailQuery
    ) -> Payload[ObservationDetailResult]:
        source = self.wxt_navigation
        if args.so_id is not None:
            result = ObservationDetailResult(
                query=args, source="live", synthetic=False, status="missing_credential",
                detail="Require Credentials. Configure EP_TDIC_TOKEN and enable live candidate discovery.",
            )
            if self.candidate_discovery is not None:
                result.synthetic = self.candidate_discovery.synthetic
                try:
                    body, evidence = await self.candidate_discovery.source_observation_detail(args.so_id)
                    result.source_observation = body
                    result.measurement = self.candidate_discovery.detail_measurement(body, args.so_id)
                    result.pos_err_unit = "arcmin"
                    result.provenance = evidence
                    result.status = "ok"
                    result.upstream_status = 200
                    result.detail = "Native WXT measurements and variability summary. Band and flux uncertainty confidence require verification."
                except LiveEPError as exc:
                    result.status = "unavailable"
                    result.upstream_status = exc.status
                    result.detail = str(exc)
            return Payload(result, status="partial" if result.status == "ok" else "unavailable",
                           synthetic=result.synthetic, warnings=[result.detail] if result.detail else [])
        if args.instrument == "WXT" and args.detnam is not None:
            result = await source.navigation(args)
            if result.navigation is not None:
                result.detail = (
                    "Copy the exact version key from navigation.all_versions into get_ep_products "
                    "inventory or manifest with this ObsID, instrument='WXT' and detector. "
                    "Navigation alone does not establish public file availability."
                )
        else:
            missing = (
                ["instrument"] if args.instrument is None
                else ["detnam"] if args.instrument == "WXT" else []
            )
            result = ObservationDetailResult(
                query=args,
                source=source.source,
                synthetic=source.synthetic,
                status="missing_selectors" if missing else "metadata_unsupported",
                missing_selectors=missing,
                detail=(
                    "The verified observation detail operation supplies WXT version "
                    "navigation by ObsID and detector."
                ),
            )
        status: ReplyStatus
        if result.status == "ok":
            status = "partial"
        elif result.status == "missing_selectors":
            status = "invalid_input"
            result.detail = (
                f"Missing observation selectors: {', '.join(result.missing_selectors)}. "
                "For WXT use a CMOS detector from a matching ObsID in check_ep_coverage. "
                "For FXT use get_ep_products inventory with the ObsID and instrument='FXT'."
            )
        elif result.status == "not_found":
            status = "empty"
            result.detail = (
                f"{result.detail or 'No WXT version map was returned.'} "
                "Check the exact ObsID and CMOS detector against check_ep_coverage. "
                "Use backend='astroquery' for ESA ObsID metadata."
            )
        else:
            status = "unavailable"
        return Payload(
            result,
            status=status,
            synthetic=result.synthetic,
            warnings=[result.detail] if result.detail else [],
        )

    async def data_inventory(self, args: InventoryQuery) -> Payload[InventoryResult]:
        result = await inventory(
            args, self.product_manifests, self.investigation.ep.list_candidates(),
            navigation_provider=self.wxt_navigation,
        )
        warnings = [result.scope]
        warnings.extend(item.detail for item in result.navigation if item.detail)
        if result.manifest_queries:
            warnings.append("Copy a confirmed manifest_queries entry into get_ep_products action='manifest'.")
        pages = [selection.manifest for selection in result.selections if selection.manifest is not None]
        if not result.obs_ids:
            status: ReplyStatus = "empty"
            warnings.append("No ObsID matched the local target associations. Try inventory with backend='astroquery' and query.target_name. Copy an exact returned ObsID into EP OpenAPI inventory.")
        elif not result.planned_selection_count:
            status = "unavailable"
            warnings.append("No EP TDIC manifest selectors were found. For WXT, find the CMOS detector through check_ep_coverage and retry inventory with instrument='WXT' and detnam.")
        elif not result.selections:
            status = "empty"
            warnings.append("The requested offset is beyond the planned EP TDIC selections.")
        elif not pages:
            status = "unavailable"
        elif result.tables or result.next_offset is not None or len(pages) != len(result.selections):
            status = "partial"
        else:
            status = "empty"
        if result.next_offset is not None:
            warnings.append(f"EP TDIC has more inventory selections. Continue with query.offset={result.next_offset} (next_offset).")
        if any(page.page.has_more for page in pages):
            warnings.append("Some EP TDIC selections have more product pages. Use manifest with the selection's next_cursor.")
        for selection in result.selections:
            if selection.manifest is None:
                query = selection.query
                http = f" (HTTP {selection.upstream_status})" if selection.upstream_status is not None else ""
                warning = (
                    f"EP TDIC {query.obs_id} {query.detnam} version {query.version} "
                    f"level {query.level} {query.product_type}: {selection.status}{http}."
                )
                if selection.detail:
                    warning += f" {selection.detail}"
                warnings.append(warning)
        return Payload(result, status=status, synthetic=self.product_manifests.provider.synthetic, warnings=warnings)

    async def product_reference(self, args: ProductReferenceQuery) -> Payload[ProductManifestLookup]:
        lookup = await self.product_manifests.lookup(args)
        page = lookup.manifest
        warnings = [lookup.detail] if lookup.detail else []
        status: ReplyStatus
        if lookup.status in ("missing_selectors", "invalid_selector"):
            status = "invalid_input"
        elif page is None:
            status = "unavailable"
        elif page.page.has_more:
            status = "partial"
            warnings.append("EP TDIC has more manifest products. Continue with the returned next_cursor.")
        else:
            status = "ok" if page.items else "empty"
        return Payload(lookup, status=status, synthetic=lookup.synthetic, warnings=warnings)

    @staticmethod
    def _coverage_status(lookup: CoverageLookup) -> ReplyStatus:
        page = lookup.coverage
        if page is None:
            return "invalid_input" if lookup.status == "invalid_request" else "unavailable"
        if not page.result_complete or page.page.has_more:
            return "partial"
        return "ok" if page.items else "empty"

    async def coverage(self, args: CoverageQuery) -> Payload[CoverageLookup]:
        lookup = await self.ep_coverage.query_coverage(args)
        return Payload(
            lookup, status=self._coverage_status(lookup), synthetic=lookup.synthetic,
            warnings=self._coverage_warnings(lookup),
        )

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
            manifest_query=args.product_manifest,
            manifest_service=self.product_manifests,
        )
        warnings = []
        if observation is None:
            warnings.append("No candidate record was available from the selected EP source. Supply an observation or use an authorized session.")
        else:
            gaps = [
                f"{name} ({finding.status})" for name, finding in report.findings.items()
                if finding.status in ("unresolved", "inaccessible", "inconsistent")
            ]
            if gaps:
                warnings.append(
                    f"{len(gaps)} measurement checks require follow-up: {', '.join(gaps[:10])}. "
                    "See findings in the validation report for the full list."
                )
            warnings.append(
                "Numerical localization, light curve and spectrum validation require matched "
                "processed products, calibration and exposure metadata."
            )
        return Payload(
            MeasurementValidationSummary(
                candidate_id=report.candidate_id,
                outcome=report.outcome,
                report_sha256=report.sha256(),
            ),
            status="unavailable" if observation is None else "partial",
            warnings=warnings,
            details=report,
            synthetic=True if report.synthetic else None,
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
            synthetic=observation.provenance.context.synthetic or None,
        )

    async def public_evidence(self, args: ArchiveLookup) -> Payload[ArchiveEvidence]:
        archives = self.investigation.archives
        if not archives.public_live:
            return Payload(None, status="unavailable", warnings=["Requires live archives."])
        result = await lookup(args, archives)
        return Payload(result, status=result.status, warnings=result.warnings, synthetic=False)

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
            warnings=result.comparison_warnings(),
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

    async def measurement_history(self, args: CandidateInput) -> Payload[TDICEvidence]:
        if self.candidate_discovery is None:
            return Payload(None, status="unavailable", warnings=["Live TDIC candidate required."])
        target = self.investigation.get_candidate(args.candidate_id)
        if target is None:
            return Payload(None, status="empty")
        context = await collect_context(target, self.candidate_discovery, self.tdic_fxt)
        gaps = context.summary.gaps
        return Payload(
            context, status="partial" if gaps else "ok",
            warnings=[f"TDIC {route}: {reason}" for route, reason in gaps.items()],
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
            allwise_radius_arcsec=args.allwise_radius_arcsec,
        )
        if run is None:
            return Payload(None, status="empty")
        dossier = run.dossier
        if self.candidate_discovery is not None and args.candidate_id is not None:
            dossier.tdic = await collect_context(
                dossier.association.observation, self.candidate_discovery, self.tdic_fxt
            )
            dossier.limitations.append(
                "TDIC context is observational evidence only. Cone matches and file selectors "
                "do not establish identity. Unverified flux bands and errors cannot support "
                "cross-band ratios or significance claims."
            )
        outcomes = archive_outcomes(dossier.association.queries)
        outcomes.extend(archive_outcomes(dossier.gcn_queries))
        if dossier.history:
            outcomes.extend(archive_outcomes(dossier.history.measurements))
            outcomes.extend(archive_outcomes(dossier.history.coverage))
        if dossier.counterpart_history:
            outcomes.extend(archive_outcomes(dossier.counterpart_history.measurements))
        warnings = []
        if dossier.tdic:
            warnings.extend(f"TDIC {route}: {reason}" for route, reason in dossier.tdic.summary.gaps.items())
        if dossier.association.region is None:
            warnings.append("The candidate lacks a usable position and search radius for counterpart queries.")
        if dossier.counterpart_history and dossier.counterpart_history.warning:
            warnings.append(f"Counterpart history: {dossier.counterpart_history.warning}")
        wise = dossier.allwise
        incomplete = bool(warnings) or (wise is not None and wise.status in ("partial", "unavailable"))
        if wise:
            warnings.extend(f"AllWISE: {note}" for note in wise.warnings)
            if not wise.warnings and wise.status in ("partial", "unavailable"):
                warnings.append(f"AllWISE via {wise.route}: {wise.status} catalogue evidence.")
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
            warnings=warnings,
            outcomes=outcomes,
            synthetic=dossier.association.observation.provenance.context.synthetic or None,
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
            region = validated_region(observation, search)
            archives = self.investigation.archives
            wise = await lookup(ArchiveLookup(dataset="allwise", position=region.center,
                                radius_arcsec=region.radius), archives) if archives.public_live else None
            dossier = build_dossier(
                await archives.catalogue(observation, search, None), allwise=wise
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
            warnings=dossier.allwise.warnings if dossier.allwise else [],
            synthetic=observation.provenance.context.synthetic or None,
        )

    async def screen_candidates(self, args: ScreenInput) -> Payload[ScreeningReport]:
        if args.tdic_query is not None:
            return await self.screen_tdic_candidates(args)
        if self.screening is None:
            return Payload(
                None,
                status="unavailable",
                synthetic=False,
                warnings=["Demo C screening dataset is not configured for this server."],
            )
        try:
            run = self.screening.screen(
                candidate_ids=args.candidate_ids,
                labels=args.labels,
                minimum_score=args.minimum_score,
                limit=args.limit,
            )
        except ScreeningInputError as exc:
            raise InvestigationInputError(str(exc)) from exc
        return Payload(
            run.report,
            status="ok" if run.report.rows else "empty",
            synthetic=run.report.synthetic,
            warnings=list(run.report.warnings),
            details=run,
        )

    async def screen_tdic_candidates(self, args: ScreenInput) -> Payload[ScreeningReport]:
        if self.candidate_discovery is None or args.tdic_query is None:
            return Payload(None, status="unavailable", synthetic=False, warnings=[
                "TDIC WXT discovery requires an authorized API session.",
            ])
        try:
            batch = await self.candidate_discovery.search_candidates(args.tdic_query)
        except LiveEPError as exc:
            self.candidate_discovery.record_failure(exc)
            return Payload(None, status="unavailable", synthetic=False, warnings=[
                f"TDIC WXT discovery failed ({exc.kind}).",
            ])
        screening, associations, failures, densities, excluded = await prepare_screening(
            batch.observations, self.investigation.archives, self.investigation.resolver,
            args.batch_size, args.candidate_ids,
        )
        run = screening.screen(
            labels=args.labels, minimum_score=args.minimum_score, limit=args.limit
        )
        warnings = list(run.report.warnings)
        if failures:
            warnings.append("Some requested rows have insufficient input for evaluation; see the dossier.")
        if any(density.sources_per_deg2 is None for density in densities.values()):
            warnings.append(
                "Some Gaia counts or matching cones are incomplete. Affected source densities "
                "and counterpart probabilities are withheld."
            )
        outcomes = [
            outcome for association in associations.values()
            for outcome in archive_outcomes(association.queries)
        ]
        outcomes.extend(
            outcome for density in densities.values() if density.count_query is not None
            for outcome in archive_outcomes([density.count_query])
        )
        incomplete = failures or any(a.status == "incomplete_search" for a in associations.values()) or any(
            density.sources_per_deg2 is None for density in densities.values()
        )
        return Payload(
            run.report,
            status="partial" if incomplete else "ok" if run.report.rows else "empty",
            outcomes=outcomes,
            synthetic=False,
            warnings=warnings,
            details=TDICScreeningResult(
                report=run.report,
                dossiers=run.dossiers,
                discovery=batch.provenance,
                discovered_count=len(batch.observations),
                selected_count=len(associations) + sum(
                    reason in {"unusable_wxt_position", "missing_reported_wxt_radius"}
                    for reason in failures.values()
                ),
                insufficient_inputs=failures,
                associations=associations,
                gaia_density=densities,
                excluded_ned_transients=excluded,
            ),
        )

    async def stellar(self, args: AssessmentInput) -> Payload[AssessmentResult]:
        return await self._assessment(args, "stellar_flare")

    async def agn(self, args: AssessmentInput) -> Payload[AssessmentResult]:
        return await self._assessment(args, "agn_activity")

