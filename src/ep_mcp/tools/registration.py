"""Register explicit MCP schemas and bound serialized tool responses."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar
from uuid import uuid4

from mcp import McpError, types
from mcp.server import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from pydantic import AnyUrl, ValidationError
from pydantic.json_schema import JsonSchemaMode, JsonSchemaValue

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.ep_observations import fxt_failure
from ep_mcp.adapters.live_ep import AuthenticatedTDIC, LiveEPError, live_ep_availability
from ep_mcp.config import EPMode, ServerConfig
from ep_mcp.models import Record
from ep_mcp.models.archive import EventRecord, XRayMeasurement
from ep_mcp.models.ep_alerts_plans import (
    EPAlertLookup,
    EPAlertLookupResult,
    EPAlertSearch,
    EPAlertUnavailable,
)
from ep_mcp.models.ep_api import (
    CandidateQuery,
    EPCapabilities,
    LiveEPAvailability,
    ProductManifestLookup,
)
from ep_mcp.models.ep_coverage import CoverageLookup, CoverageQuery
from ep_mcp.models.ep_observations import (
    FXTSearchResult,
    ObservationDetailResult,
)
from ep_mcp.models.epsa import EPSALookup
from ep_mcp.models.measurement_report import (
    CandidateSource,
    EPMeasurementValidationReport,
)
from ep_mcp.models.observation import Observation
from ep_mcp.repositories.results import PREFIX, ResultStore
from ep_mcp.services.association import AssociationResult
from ep_mcp.services.history import HistoricalInvestigation
from ep_mcp.services.assessment import CandidateDossier
from ep_mcp.services.candidate_investigation import InvestigationInputError
from ep_mcp.services.data_inventory import InventoryResult
from ep_mcp.tools.operations import Operations, Payload
from ep_mcp.tools.schemas import (
    ArchiveBatch,
    ArchiveOutcome,
    AssessmentInput,
    AssessmentResult,
    AssociationInput,
    CandidateDiscoveryResult,
    CandidateInput,
    CandidateListInput,
    CandidatePage,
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
    ResultReference,
    ResultT,
    ToolReply,
    VetInput,
    XRayInput,
)

LOGGER = logging.getLogger(__name__)
INLINE_BYTES = 24 * 1024
CAPABILITIES_URI = "ep://capabilities"
INVESTIGATION_TOOLS = {
    "search_catalog_counterparts",
    "assess_stellar_flare",
    "assess_agn",
    "vet_ep_candidate",
    "validate_ep_measurements",
}
CANDIDATE_TOOLS = INVESTIGATION_TOOLS | {"get_ep_candidate"}
CREDENTIAL_FIELDS = {
    "apikey",
    "password",
    "authorization",
    "token",
    "tdictoken",
    "eptdictoken",
    "credential",
    "credentials",
    "clientsecret",
    "accesstoken",
    "refreshtoken",
}
A = TypeVar("A", bound=Record)


def _schema(
    model: type[Record], *, mode: JsonSchemaMode = "validation"
) -> JsonSchemaValue:
    schema = model.model_json_schema(mode=mode)
    json_value = schema.get("$defs", {}).get("JsonValue")
    if json_value == {}:
        # Pydantic represents its opaque JSON value type with an empty definition.
        json_value["anyOf"] = [
            {"type": kind}
            for kind in ("null", "boolean", "number", "string", "array", "object")
        ]
    return schema


def _status(outcomes: list[ArchiveOutcome], *, has_result: bool) -> ReplyStatus:
    states = {entry.outcome.status for entry in outcomes}
    if not states:
        return "ok" if has_result else "empty"
    if states <= {"ok", "empty", "nondetection"}:
        return "ok" if has_result and states - {"empty"} else "empty"
    if states & {"ok", "empty", "nondetection", "partial"}:
        return "partial"
    if states == {"invalid_input"}:
        return "invalid_input"
    return "unavailable"


def _describe_partial_vetting(
    dossier: CandidateDossier, outcomes: list[ArchiveOutcome]
) -> str:
    completed: list[str] = []
    incomplete: list[str] = []
    counterpart = dossier.counterpart_history
    counterpart_count = len(counterpart.measurements) if counterpart else 0
    for index, entry in enumerate(outcomes):
        outcome = entry.outcome
        label = outcome.provider
        if outcome.release:
            label += f" {outcome.release}"
        elif outcome.provider == "HiLIGT":
            parameters = outcome.query.get("parameters")
            mission = parameters.get("mission") if isinstance(parameters, dict) else None
            if isinstance(mission, str):
                label += f" {mission}"
        if index >= len(outcomes) - counterpart_count:
            label += " (counterpart position)"
        line = (
            f"- {label} / {outcome.operation}: {outcome.status} "
            f"({entry.returned_count} returned)"
        )
        if entry.query_complete:
            completed.append(f"{line}. {outcome.detail[:360]}" if outcome.detail else line)
            continue
        reasons = []
        if entry.truncated:
            reasons.append("Results were truncated.")
        if entry.next_cursor is not None:
            reasons.append("A continuation page remains.")
        if outcome.detail:
            reasons.append(outcome.detail)
        reasons.extend(entry.warnings)
        detail = " ".join(dict.fromkeys(reasons)) or "No further diagnostic was reported."
        incomplete.append(f"{line}. {detail[:360]}")
    lines = [
        f"Completed queries ({len(completed)})",
        *completed,
        f"Incomplete queries ({len(incomplete)})",
        *incomplete,
    ]
    if counterpart and counterpart.warning:
        lines.append(f"Counterpart history: {counterpart.warning}")
    return "\n".join(lines)


def _shorten_provider_diagnostics(reply: ToolReply[ResultT]) -> None:
    reply.warnings.append("Provider diagnostics were shortened in this reply.")
    for entry in reply.provider_outcomes:
        entry.warnings = ()
        entry.endpoint = None
        entry.outcome = entry.outcome.model_copy(update={"query": {}, "detail": None})


def _input_warnings(model: type[Record], error: ValidationError) -> list[str]:
    """Report schema fields and constraints without echoing submitted values."""
    warnings = []
    for issue in error.errors(
        include_input=False, include_context=False, include_url=False
    )[:4]:
        location = issue["loc"]
        field = location[0] if location and location[0] in model.model_fields else None
        match issue["type"]:
            case "value_error":
                # The input models' custom validators supply fixed messages.
                message = issue["msg"].removeprefix("Value error, ")
            case (
                "missing"
                | "less_than"
                | "less_than_equal"
                | "greater_than"
                | "greater_than_equal"
                | "finite_number"
                | "int_type"
                | "float_type"
                | "string_type"
                | "string_too_short"
                | "string_too_long"
                | "timezone_aware"
            ):
                message = issue["msg"]
            case "extra_forbidden":
                message = "Unexpected field. Use only fields in the tool input schema."
            case _:
                message = "Use the type and format defined in the tool input schema."
        warnings.append(f"{field} — {message}" if field is not None else message)
    return warnings


@dataclass(frozen=True)
class Publication:
    config: ServerConfig
    store: ResultStore
    synthetic_ep: bool
    candidate_mode: EPMode | None = None
    secret: EPCredential | None = None

    @property
    def mode(self) -> EPMode:
        return self.candidate_mode or self.config.ep_mode

    def render(
        self, result_type: type[ToolReply[ResultT]], payload: Payload[ResultT]
    ) -> types.CallToolResult:
        reply = result_type(
            request_id=uuid4().hex,
            ep_mode=self.mode,
            archive_mode=self.config.archive_mode,
            status=payload.status
            or _status(payload.outcomes, has_result=payload.result is not None),
            synthetic=(
                self.synthetic_ep or self.config.archive_mode == "fixture"
                if payload.synthetic is None
                else payload.synthetic
            ),
            result=payload.result,
            warnings=payload.warnings,
            provider_outcomes=payload.outcomes,
        )
        if (
            reply.status == "partial"
            and isinstance(reply.result, DossierSummary)
            and isinstance(payload.details, CandidateDossier)
        ):
            reply.result.description = _describe_partial_vetting(
                payload.details, reply.provider_outcomes
            )
        if self.secret is not None and (
            self.secret.is_present_in(reply.model_dump_json())
            or (
                payload.details is not None
                and self.secret.is_present_in(payload.details.model_dump_json())
            )
        ):
            reply = result_type(
                request_id=reply.request_id,
                ep_mode=self.mode,
                archive_mode=self.config.archive_mode,
                status="error",
                synthetic=reply.synthetic,
                warnings=["Result withheld because it contained credential material."],
            )
            payload = Payload(None)
        if payload.details:
            self._reference(reply, payload.details)
        if (
            reply.status == "partial"
            and isinstance(reply.result, DossierSummary)
            and isinstance(payload.details, CandidateDossier)
        ):
            if reply.details is None:
                description = reply.result.description or _describe_partial_vetting(
                    payload.details, reply.provider_outcomes
                )
                reply.result.description = f"{description}\n{reply.warnings[-1]}"
            # Keep the summary inline when query bodies cause an overflow.
            if len(reply.model_dump_json().encode("utf-8")) > INLINE_BYTES:
                _shorten_provider_diagnostics(reply)
        if len(reply.model_dump_json().encode("utf-8")) > INLINE_BYTES:
            if (
                reply.details is None
                and payload.result is not None
                and payload.details is None
            ):
                self._reference(reply, payload.result)
            reply.result = None
            reference = reply.details.uri if reply.details else None
            if reference:
                # 数据仍在资源里，所以状态不能是 ok——否则调用方会以为"没有数据"
                reply.status = "partial"
                reply.warnings.append(
                    f"Inline response limit exceeded; read {reference} for the full result."
                )
            else:
                reply.warnings.append(
                    "Inline response limit exceeded and no result resource is available."
                )
            if len(reply.model_dump_json().encode("utf-8")) > INLINE_BYTES:
                _shorten_provider_diagnostics(reply)
        return types.CallToolResult(
            isError=reply.status in ("invalid_input", "error"),
            content=[types.TextContent(type="text", text=reply.model_dump_json())],
            structuredContent=reply.model_dump(mode="json"),
        )

    def _reference(self, reply: ToolReply[ResultT], result: Record) -> None:
        payload = (
            result.canonical_json()
            if isinstance(result, (CandidateDossier, EPMeasurementValidationReport))
            else result.model_dump_json()
        )
        snapshot_id = self.store.save(payload)
        if snapshot_id:
            reply.details = ResultReference(
                snapshot_id=snapshot_id, uri=PREFIX + snapshot_id
            )
        else:
            if reply.status in ("ok", "empty"):
                reply.status = "partial"
            reply.warnings.append(
                "Detailed result exceeded the snapshot storage budget."
            )


class RegisteredTool(Protocol):
    def definition(self) -> types.Tool: ...
    async def execute(
        self,
        arguments: dict[str, object],
        operations: Operations,
        publication: Publication,
        *,
        live: LiveToolAccess | None = None,
        notice: str | None = None,
    ) -> types.CallToolResult: ...


@dataclass(frozen=True)
class Tool(Generic[A, ResultT]):
    name: str
    description: str
    input_type: type[A]
    output_type: type[ToolReply[ResultT]]
    run: Callable[[Operations, A], Awaitable[Payload[ResultT]]]

    def definition(self) -> types.Tool:
        return types.Tool(
            name=self.name,
            description=self.description,
            annotations=types.ToolAnnotations(
                readOnlyHint=True,
                destructiveHint=False,
                idempotentHint=True,
            ),
            inputSchema=_schema(self.input_type),
            outputSchema=_schema(self.output_type, mode="serialization"),
        )

    async def execute(
        self,
        arguments: dict[str, object],
        operations: Operations,
        publication: Publication,
        *,
        live: LiveToolAccess | None = None,
        notice: str | None = None,
    ) -> types.CallToolResult:
        try:
            input_value = self.input_type.model_validate_json(
                json.dumps(arguments), strict=True
            )
        except ValidationError as exc:
            return publication.render(
                self.output_type,
                Payload(
                    None,
                    status="invalid_input",
                    warnings=_input_warnings(self.input_type, exc),
                ),
            )
        except (ValueError, TypeError):
            return publication.render(
                self.output_type,
                Payload(
                    None,
                    status="invalid_input",
                    warnings=[
                        "Invalid arguments. Check the tool input schema and required combinations."
                    ],
                ),
            )
        try:
            if live is not None:
                await live.authorize()
            payload = await self.run(operations, input_value)
            if live is not None:
                if self.name in INVESTIGATION_TOOLS:
                    await live.authorize()
                live.ensure_active()
            if notice is not None:
                payload.warnings.append(notice)
            return publication.render(self.output_type, payload)
        except LiveEPError:
            raise
        except InvestigationInputError as exc:
            return publication.render(
                self.output_type,
                Payload(None, status="invalid_input", warnings=[str(exc)]),
            )
        except Exception:
            LOGGER.error("tool_execution_error", extra={"operation": self.name})
            return publication.render(
                self.output_type,
                Payload(None, status="error", warnings=["Tool execution failed."]),
            )


@dataclass
class LiveToolAccess:
    """A connection-owned binding of protected operations and results."""

    provider: AuthenticatedTDIC
    operations: Operations
    publication: Publication
    state: LiveEPAvailability = "available"

    def record_failure(self, error: LiveEPError) -> None:
        self.state = live_ep_availability(error)
        if self.state in ("expired", "revoked", "denied", "authentication_failed"):
            self.publication.store.clear()

    async def authorize(self) -> None:
        try:
            await self.provider.revalidate()
        except LiveEPError as exc:
            self.record_failure(exc)
            raise
        self.state = "available"

    def ensure_active(self) -> None:
        try:
            self.provider.ensure_active()
        except LiveEPError as exc:
            self.record_failure(exc)
            raise


def _contains_credential(
    arguments: dict[str, object], secret: EPCredential | None
) -> bool:
    pending: list[object] = [arguments]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if any(
                re.sub(r"[^a-z0-9]", "", key.lower()) in CREDENTIAL_FIELDS
                for key in item
                if isinstance(key, str)
            ):
                return True
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
        elif (
            isinstance(item, str) and secret and secret.is_present_in(json.dumps(item))
        ):
            return True
    return False


def register_tools(
    server: Server[object, types.ClientRequest],
    operations: Operations,
    publication: Publication,
    *,
    live: LiveToolAccess | None = None,
    fxt: LiveToolAccess | None = None,
    discovery: LiveToolAccess | None = None,
    unavailable: LiveEPAvailability = "disabled",
    local_snapshot: bool = True,
    secret: EPCredential | None = None,
) -> None:
    def capabilities_snapshot() -> EPCapabilities:
        state = live.state if live else unavailable
        return EPCapabilities(
            candidate_mode="live" if state == "available" else publication.mode,
            live_candidate_metadata=state,
            local_candidate_snapshot=local_snapshot,
        )

    async def measurement_report(
        selected: Operations, args: MeasurementValidationInput
    ) -> Payload[MeasurementValidationSummary]:
        source: CandidateSource = (
            "supplied"
            if args.observation is not None
            else "live"
            if live is not None and selected is live.operations
            else publication.mode
        )
        return await selected.measurement_report(args, capabilities_snapshot(), source)

    async def fxt_search(
        selected: Operations, args: FXTSearchInput
    ) -> Payload[FXTSearchResult | EPSALookup]:
        try:
            return await selected.query_fxt(args)
        except LiveEPError as exc:
            assert fxt is not None
            fxt.record_failure(exc)
            return selected.fxt_reply(
                fxt_failure(args, exc, synthetic=fxt.publication.synthetic_ep)
            )

    async def candidate_discovery(
        selected: Operations, args: CandidateQuery
    ) -> Payload[CandidateDiscoveryResult]:
        try:
            return await selected.discover_candidates(args)
        except LiveEPError as exc:
            assert discovery is not None
            discovery.record_failure(exc)
            synthetic = discovery.publication.synthetic_ep
            return Payload(
                CandidateDiscoveryResult(
                    query=args,
                    access_state=discovery.state,
                    error_kind=exc.kind,
                    upstream_status=exc.status,
                    truncated=True if exc.kind == "oversize" else None,
                    synthetic=synthetic,
                ),
                status="unavailable",
                synthetic=synthetic,
                warnings=[str(exc)],
            )

    tools: dict[str, RegisteredTool] = {
        "check_ep_coverage": Tool(
            "check_ep_coverage",
            "Check a point in ICRS degrees against public FXT or WXT archival geometry "
            "over a timezone-qualified window of up to 30 days. An empty match is unknown.",
            CoverageQuery,
            ToolReply[CoverageLookup],
            Operations.coverage,
        ),
        "get_data_inventory": Tool(
            "get_data_inventory",
            "Discover EP product references by snapshot target name or 11-digit ObsID. "
            "Set backend='astroquery' for a live ESA EPSA target-name or ObsID search. "
            "Read tables[].markdown for type, level, filename and size per detector/version. Continue with next_offset. Availability is limited to the reported search scope.",
            EPInventoryInput,
            ToolReply[InventoryResult | EPSALookup],
            Operations.query_inventory,
        ),
        "get_data_product_reference": Tool(
            "get_data_product_reference",
            "List public EP product metadata and references for an exact instrument, ObsID, "
            "level, detector (detnam), version and short product type. If the user has "
            "not specified a selector, ask for the missing values and explain what they "
            "mean and which choices the API accepts. You can pass the known selectors "
            "with the ObsID to get this guidance in result.detail without an archive request. "
            "FXT uses FXTA or FXTB and an exact HLver. Confirm the version with the user "
            "when unknown. Set backend='astroquery' for public ESA product metadata by "
            "ObsID and optional instrument or supported ObsCore product type. This retrieves metadata only.",
            EPProductInput,
            ToolReply[ProductManifestLookup | EPSALookup],
            Operations.query_product,
        ),
        "search_fxt_observations": Tool(
            "search_fxt_observations",
            "Search FXT by authorized position or EP source ID. A position and time window "
            "use public point coverage. Set backend='astroquery' with a position for a "
            "credential-free cone search of ESA FXT product coordinates.",
            FXTSearchInput,
            ToolReply[FXTSearchResult | EPSALookup],
            fxt_search,
        ),
        "get_ep_observation": Tool(
            "get_ep_observation",
            "Read authorized WXT source-observation detail by so_id. "
            "Use obs_id and detector for WXT version navigation. Set backend='astroquery' "
            "with obs_id to read public ESA archive metadata for FXT or WXT.",
            EPObservationInput,
            ToolReply[ObservationDetailResult | EPSALookup],
            Operations.query_observation,
        ),
        "list_ep_transient_candidates": Tool(
            "list_ep_transient_candidates",
            "Query authorized WXT/SY01 candidate detections in a strict open UTC time window "
            "of up to three days, with an optional sky cone.",
            CandidateQuery,
            ToolReply[CandidateDiscoveryResult],
            candidate_discovery,
        ),
        "search_ep_alerts": Tool(
            "search_ep_alerts",
            "Search native EP alerts. Currently unavailable through EP Swagger.",
            EPAlertSearch,
            ToolReply[EPAlertUnavailable],
            Operations.ep_alerts,
        ),
        "get_ep_alerts": Tool(
            "get_ep_alerts",
            "Find published GCN Circulars and ATels by name, labeled ObsID, so_id or EP id. "
            "GCN and ATel are searched by default. The optional inclusive UTC window filters "
            "publication time. Use atel_publication_id to read a known ATel directly. "
            "Enable public queries with --ep-alerts-live or live archive mode.",
            EPAlertLookup,
            ToolReply[EPAlertLookupResult],
            Operations.get_ep_alerts,
        ),
        "list_ep_candidates": Tool(
            "list_ep_candidates",
            "Use when: you need to discover which candidates exist before analysing one, or to page the local snapshot.\n"
            "Requires: optionally limit (1-50, default 5; larger pages may exceed the 24 KB inline reply limit and are then served as a resource), cursor, window.\n"
            "Returns: candidate summaries and next_cursor; page again with that cursor.\n"
            "Do not: fetch evidence for one candidate here - use vet_ep_candidate.",
            CandidateListInput,
            ToolReply[CandidatePage],
            Operations.list_candidates,
        ),
        "get_ep_candidate": Tool(
            "get_ep_candidate",
            "Use when: you need one candidate's normalized position, flux, radius and provenance.\n"
            "Requires: candidate_id from list_ep_candidates.\n"
            "Returns: one observation record only; no counterpart or historical evidence.\n"
            "Do not: read it as a scientific assessment - use vet_ep_candidate.",
            CandidateInput,
            ToolReply[Observation],
            Operations.get_candidate,
        ),
        "validate_ep_measurements": Tool(
            "validate_ep_measurements",
            "Use when: you need to know whether a candidate's metadata, product references and cross-product consistency are usable, or look up its public product manifest.\n"
            "Requires: candidate_id.\n"
            "Returns: a validation report resource at details.uri; status is normally 'partial' because findings are the point, not a failure.\n"
            "Do not: treat 'partial' as an error, or expect the measurements themselves.",
            MeasurementValidationInput,
            ToolReply[MeasurementValidationSummary],
            measurement_report,
        ),
        "search_catalog_counterparts": Tool(
            "search_catalog_counterparts",
            "Use when: you need ranked SIMBAD, NED and Gaia alternatives for a candidate or an explicit coordinate.\n"
            "Requires: candidate_id, or position plus search{frame, radius_override_arcsec, rationale}. If the user supplies no positional error, choose a conservative radius yourself and justify it in rationale; a position without a radius is rejected.\n"
            "Returns: ranked alternatives with separations; their identifiers are the counterpart_id values that assess_* tools require.\n"
            "Do not: read the top rank as an identification.",
            AssociationInput,
            ToolReply[AssociationResult],
            Operations.catalogue,
        ),
        "search_xray_counterparts": Tool(
            "search_xray_counterparts",
            "Use when: you need published ROSAT 2RXS or eROSITA DR1 Main catalogue detections near a position.\n"
            "Requires: position and radius_arcsec.\n"
            "Returns: per-provider survey detections with coverage outcomes.\n"
            "Do not: use it for historical flux limits - that is get_historical_xray_constraints.",
            XRayInput,
            ToolReply[ArchiveBatch[XRayMeasurement]],
            Operations.xray,
        ),
        "get_historical_xray_constraints": Tool(
            "get_historical_xray_constraints",
            "Use when: you need past X-ray detections or upper limits at a position (HiLIGT first, plus native ROSAT and eROSITA limits).\n"
            "Requires: position and radius_arcsec. There is no candidate_id input, so read the position from get_ep_candidate first.\n"
            "Returns: grouped measurements, coverage and pointing metadata; ratios stay null when bands or absorption are incompatible.\n"
            "Do not: treat a pointing or an empty cone as a flux limit.",
            HistoryInput,
            ToolReply[HistoricalInvestigation],
            Operations.history,
        ),
        "search_gcn_context": Tool(
            "search_gcn_context",
            "Use when: you need GCN Circular context for an event name or a submission-time window.\n"
            "Requires: name, or window; supply at least one.\n"
            "Returns: Circular records with provenance and a cursor.\n"
            "Do not: treat a text search as a positional match.",
            GcnInput,
            ToolReply[ArchiveBatch[EventRecord]],
            Operations.gcn,
        ),
        "assess_stellar_flare": Tool(
            "assess_stellar_flare",
            "Use when: you have one counterpart and want the conditional stellar-flare assessment (luminosity, L_X/L_bol, energy).\n"
            "Requires: candidate_id and counterpart_id taken from the alternatives returned by search_catalog_counterparts.\n"
            "Returns: a conditional assessment that abstains when distance or flux is missing.\n"
            "Do not: expect a classification; insufficient evidence is reported as such.",
            AssessmentInput,
            ToolReply[AssessmentResult],
            Operations.stellar,
        ),
        "assess_agn": Tool(
            "assess_agn",
            "Use when: you have one counterpart and want host and transient AGN assessments kept separate.\n"
            "Requires: candidate_id and counterpart_id taken from the alternatives returned by search_catalog_counterparts.\n"
            "Returns: host status and transient assessment as separate fields, each able to abstain.\n"
            "Do not: read a soft-band flux alone as AGN evidence.",
            AssessmentInput,
            ToolReply[AssessmentResult],
            Operations.agn,
        ),
        "vet_ep_candidate": Tool(
            "vet_ep_candidate",
            "Use when: you want the whole picture for one candidate in a single call. It already runs candidate retrieval, catalogue search, GCN context, historical constraints and the stellar/AGN assessments.\n"
            "Requires: candidate_id, or position plus search{frame, radius_override_arcsec, rationale}. If the user supplies no positional error, choose a conservative radius yourself and justify it in rationale.\n"
            "Returns: triage summary, counts, provider outcomes and details.uri; read that resource for the full dossier.\n"
            "Do not: run the atomic tools first to assemble the same pipeline; use them only for a single step or a different scope.",
            VetInput,
            ToolReply[DossierSummary],
            Operations.vet,
        ),
    }
    definitions = [tool.definition() for tool in tools.values()]

    @server.list_tools()  # type: ignore[no-untyped-call, untyped-decorator]
    async def list_tools() -> list[types.Tool]:
        return definitions

    @server.call_tool(validate_input=False)  # type: ignore[untyped-decorator]
    async def call_tool(
        name: str, arguments: dict[str, object]
    ) -> types.CallToolResult:
        if _contains_credential(arguments, secret):
            return publication.render(
                ToolReply[Record],
                Payload(
                    None,
                    status="invalid_input",
                    warnings=["Credentials are not tool inputs."],
                ),
            )
        tool = tools.get(name)
        if tool is None:
            return publication.render(
                ToolReply[Record],
                Payload(None, status="invalid_input", warnings=["Unknown tool."]),
            )
        if (
            name == "search_fxt_observations"
            and fxt is not None
            and arguments.get("window") is None
            and arguments.get("backend", "ep_openapi") == "ep_openapi"
        ):
            return await tool.execute(arguments, fxt.operations, fxt.publication)
        if discovery is not None and (
            name == "list_ep_transient_candidates"
            or (
                name == "get_ep_observation"
                and arguments.get("so_id") is not None
                and arguments.get("backend", "ep_openapi") == "ep_openapi"
            )
        ):
            return await tool.execute(arguments, discovery.operations, discovery.publication)
        needs_candidate = name == "list_ep_candidates" or (
            name in CANDIDATE_TOOLS and arguments.get("candidate_id") is not None
        )
        if live is not None and needs_candidate:
            try:
                return await tool.execute(
                    arguments, live.operations, live.publication, live=live
                )
            except LiveEPError as exc:
                live.record_failure(exc)
        notice = (
            "Live EP candidate access is unavailable. This result uses the credential-free source."
            if needs_candidate and publication.config.ep_mode == "live"
            else None
        )
        return await tool.execute(arguments, operations, publication, notice=notice)

    @server.list_resources()  # type: ignore[no-untyped-call, untyped-decorator]
    async def list_resources() -> list[types.Resource]:
        return [
            types.Resource(
                uri=AnyUrl(CAPABILITIES_URI),
                name="EP capability availability",
                description="Credential-free services and current live candidate access.",
                mimeType="application/json",
            )
        ]

    @server.list_resource_templates()  # type: ignore[no-untyped-call, untyped-decorator]
    async def templates() -> list[types.ResourceTemplate]:
        return [
            types.ResourceTemplate(
                uriTemplate=PREFIX + "{snapshot_id}",
                name="Detailed EP tool result",
                description="A JSON result retained by this stdio connection.",
                mimeType="application/json",
            )
        ]

    @server.read_resource()  # type: ignore[no-untyped-call, untyped-decorator]
    async def read_resource(uri: AnyUrl) -> list[ReadResourceContents]:
        if str(uri) == CAPABILITIES_URI:
            if live is not None:
                try:
                    await live.authorize()
                except LiveEPError:
                    pass
            return [
                ReadResourceContents(
                    content=capabilities_snapshot().model_dump_json(),
                    mime_type="application/json",
                )
            ]
        match = re.fullmatch(re.escape(PREFIX) + r"([0-9a-f]{32})", str(uri))
        payload = publication.store.read(match[1]) if match else None
        for protected in (live, fxt, discovery if discovery is not live else None):
            if (
                match
                and payload is None
                and protected is not None
                and protected.publication.store.contains(match[1])
            ):
                try:
                    await protected.authorize()
                    protected.ensure_active()
                except LiveEPError:
                    pass
                else:
                    payload = protected.publication.store.read(match[1])
        if payload is None:
            raise McpError(
                types.ErrorData(
                    code=types.INVALID_PARAMS,
                    message="Result reference is unavailable.",
                )
            )
        return [ReadResourceContents(content=payload, mime_type="application/json")]


