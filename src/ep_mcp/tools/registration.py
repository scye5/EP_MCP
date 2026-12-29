"""Register explicit MCP schemas and bound serialized tool responses."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import cache
from typing import Annotated, Generic, Literal, Protocol, TypeVar
from uuid import uuid4

from mcp import McpError, types
from mcp.server.lowlevel.helper_types import ReadResourceContents
from pydantic import AnyUrl, Field, TypeAdapter, ValidationError
from pydantic.json_schema import JsonSchemaMode, JsonSchemaValue

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.tdic import (
    FirstObservation, LatestTA, MeasuredFXT, ProcessedProduct, ProcessedQuery,
    ProductMetadataQuery, ResolveTarget,
    RecentWXT, TAHistory, TDICRead, WXTHistory, WXTObservations, NoMatchHistory, TDICEvidence,
)
from ep_mcp.adapters.ep_observations import fxt_failure
from ep_mcp.adapters.live_ep import AuthenticatedTDIC, LiveEPError, live_ep_availability
from ep_mcp.config import EPMode, ServerConfig
from ep_mcp.models.remote_archive import ArchiveEvidence, ArchiveLookup
from ep_mcp.models import Record
from ep_mcp.models.archive import EventRecord, XRayMeasurement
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
from ep_mcp.models.screening import ScreeningReport, ScreeningResult
from ep_mcp.repositories.results import PREFIX, ResultStore, page_count, result_page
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
    CandidateDiscoveryInput,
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
    TOOL_ERROR_STATUSES,
    ResultReference,
    ResultTransfer,
    ResultT,
    ScreenInput,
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
    "get_ep_measurement_history",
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


@cache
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


def _discovery_schema(schema: JsonSchemaValue) -> JsonSchemaValue:
    """Omit display titles while preserving constraints and caller guidance."""
    compact = {key: value for key, value in schema.items() if key != "title"}
    for key in ("$defs", "properties", "patternProperties", "dependentSchemas"):
        if key in schema:
            compact[key] = {
                name: _discovery_schema(child) for name, child in schema[key].items()
            }
    for key in ("anyOf", "allOf", "oneOf", "prefixItems"):
        if key in schema:
            compact[key] = [_discovery_schema(child) for child in schema[key]]
    for key in (
        "items", "additionalProperties", "propertyNames", "contains", "not", "if",
        "then", "else", "unevaluatedItems", "unevaluatedProperties",
    ):
        if isinstance(schema.get(key), dict):
            compact[key] = _discovery_schema(schema[key])
    return compact


def _discovery_tool(tool: types.Tool) -> types.Tool:
    return tool.model_copy(update={
        "inputSchema": _discovery_schema(tool.inputSchema),
        "outputSchema": None,
    })


def _status(outcomes: list[ArchiveOutcome], *, has_result: bool) -> ReplyStatus:
    states = {entry.outcome.status for entry in outcomes}
    if not states:
        return "ok" if has_result else "empty"
    if all(entry.query_complete for entry in outcomes):
        return "ok" if has_result and states - {"empty"} else "empty"
    if states & {"ok", "empty", "nondetection", "partial"}:
        return "partial"
    if states == {"invalid_input"}:
        return "invalid_input"
    return "unavailable"


def _archive_label(entry: ArchiveOutcome) -> str:
    outcome = entry.outcome
    if outcome.release:
        return f"{outcome.provider} {outcome.release}"
    if outcome.provider == "HiLIGT":
        parameters = outcome.query.get("parameters")
        mission = parameters.get("mission") if isinstance(parameters, dict) else None
        if isinstance(mission, str):
            return f"HiLIGT {mission}"
    return outcome.provider


def _archive_gap(entry: ArchiveOutcome) -> str:
    reasons = []
    if entry.truncated:
        reasons.append("Results were truncated.")
    if entry.next_cursor is not None:
        reasons.append("A continuation page remains.")
    if entry.outcome.detail:
        reasons.append(entry.outcome.detail)
    reasons.extend(entry.warnings)
    return " ".join(dict.fromkeys(reasons))[:360]


def _archive_warnings(outcomes: list[ArchiveOutcome]) -> list[str]:
    warnings = []
    for entry in outcomes:
        if entry.query_complete:
            continue
        outcome = entry.outcome
        label = _archive_label(entry)
        line = f"{label} / {outcome.operation}: {outcome.status}."
        if detail := _archive_gap(entry):
            line += f" {detail}"
        warnings.append(line)
    unique = list(dict.fromkeys(warnings))
    limit = 10
    if len(unique) > limit:
        return [*unique[:limit], f"{len(unique) - limit} more gaps are listed in provider_outcomes."]
    return unique


def _describe_partial_vetting(
    dossier: CandidateDossier, outcomes: list[ArchiveOutcome]
) -> str:
    completed: list[str] = []
    incomplete: list[str] = []
    counterpart = dossier.counterpart_history
    counterpart_count = len(counterpart.measurements) if counterpart else 0
    for index, entry in enumerate(outcomes):
        outcome = entry.outcome
        label = _archive_label(entry)
        if index >= len(outcomes) - counterpart_count:
            label += " (counterpart position)"
        line = (
            f"- {label} / {outcome.operation}: {outcome.status} "
            f"({entry.returned_count} returned)"
        )
        if entry.query_complete:
            completed.append(f"{line}. {outcome.detail[:360]}" if outcome.detail else line)
            continue
        detail = _archive_gap(entry) or "No further diagnostic was reported."
        incomplete.append(f"{line}. {detail}")
    lines = [
        f"Completed queries ({len(completed)})",
        *completed,
        f"Incomplete queries ({len(incomplete)})",
        *incomplete,
    ]
    if dossier.tdic:
        context = dossier.tdic.summary
        lines.append(
            f"TDIC checked {context.audited_rows} measurement rows across query routes. "
            f"{context.outside_search_radius} outside 210 arcsec. "
            f"{context.missing_bands} without a reported flux band. "
            f"{context.missing_error_definitions} reported errors lack a full definition."
        )
        lines.extend(f"TDIC {name} / {reason}" for name, reason in context.gaps.items())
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

    @staticmethod
    def _withhold_synthetic(reply: ToolReply[ResultT], details: Record | None) -> bool:
        return reply.synthetic or _marked_synthetic(reply.model_dump()) or (
            details is not None and _marked_synthetic(details.model_dump())
        )

    def render(
        self, result_type: type[ToolReply[ResultT]], payload: Payload[ResultT],
        *, source: str | None = None,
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
        if reply.status in ("partial", "unavailable"):
            reply.warnings = list(dict.fromkeys([
                *_archive_warnings(reply.provider_outcomes), *reply.warnings,
            ]))
        if reply.status == "partial" and not reply.warnings:
            LOGGER.warning("partial_result_missing_diagnostic")
            reply.warnings.append(
                "The result lacks a provider completion report. Its completeness could not be verified."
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
        if self._withhold_synthetic(reply, payload.details):
            reply = result_type(request_id=reply.request_id, ep_mode=self.mode,
                                archive_mode=self.config.archive_mode, status="error",
                                synthetic=True, warnings=["Synthetic result withheld."])
            payload = Payload(None)
        reply.configured_ep_mode = "live" if self.config.ep_mode == "live" else "offline"
        sources = {item.outcome.provider for item in reply.provider_outcomes}
        if source and reply.status not in ("error", "invalid_input"):
            sources.add(source)
        for record in (reply.result, payload.details):
            if record is not None:
                sources.update(_evidence_sources(record))
        reply.data_sources = sorted(sources)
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
            reply.warnings.append(
                "Use resources/read on details.transfer.first_uri for the complete result."
                if reply.details is not None
                else "Inline response limit exceeded and no detailed snapshot is available."
            )
            if len(reply.model_dump_json().encode("utf-8")) > INLINE_BYTES:
                _shorten_provider_diagnostics(reply)
        return types.CallToolResult(
            isError=reply.status in TOOL_ERROR_STATUSES,
            content=[types.TextContent(type="text", text=reply.model_dump_json())],
            structuredContent=reply.model_dump(mode="json"),
        )

    def _reference(self, reply: ToolReply[ResultT], result: Record) -> None:
        payload = (
            result.canonical_json()
            if isinstance(
                result, (CandidateDossier, EPMeasurementValidationReport, ScreeningResult)
            )
            else result.model_dump_json()
        )
        snapshot_id = self.store.save(payload)
        if snapshot_id:
            reply.details = ResultReference(
                snapshot_id=snapshot_id,
                uri=PREFIX + snapshot_id,
                page_count=page_count(payload),
                first_page_uri=f"{PREFIX}{snapshot_id}/pages/1",
                chunk_count=self.store.chunk_count(snapshot_id),
                first_chunk_uri=f"{PREFIX}{snapshot_id}/chunks/1",
                transfer=ResultTransfer(**self.store.transfer_metadata(snapshot_id)),
            )
        else:
            if reply.status in ("ok", "empty"):
                reply.status = "partial"
            reply.warnings.append(
                "Detailed result exceeded the snapshot storage budget."
            )


def _evidence_sources(record: Record) -> set[str]:
    """Index actual providers before large results move to paged resources."""
    providers: set[str] = set()
    pending: list[object] = [record]
    while pending:
        item = pending.pop()
        if isinstance(item, Record):
            provider = getattr(item, "provider", None)
            if isinstance(provider, str) and len(provider) <= 128:
                providers.add(provider)
            pending.extend(vars(item).values())
        elif isinstance(item, (tuple, list)):
            pending.extend(item)
    return providers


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
                candidate_id = arguments.get("candidate_id")
                if isinstance(candidate_id, str) and operations.candidate_discovery:
                    await operations.candidate_discovery.resolve_missing(candidate_id)
            payload = await self.run(operations, input_value)
            if live is not None:
                if self.name in INVESTIGATION_TOOLS:
                    await live.authorize()
                live.ensure_active()
            if notice is not None:
                payload.warnings.append(notice)
            source = None
            if arguments.get("backend") == "astroquery":
                source = "ESA EPSA"
            elif arguments.get("observation") is not None:
                source = "supplied observation"
            elif live is not None or publication.mode == "live":
                source = "EP TDIC"
            elif self.name == "list_ep_candidates" or arguments.get("candidate_id") is not None:
                source = "EP offline export"
            elif self.name == "check_ep_coverage" or (
                self.name == "search_fxt_observations" and arguments.get("window") is not None
            ):
                source = f"EP coverage ({publication.config.coverage_mode})"
            elif self.name in ("get_data_inventory", "get_data_product_reference"):
                source = f"EP product metadata ({publication.config.product_mode})"
            elif self.name in ("get_ep_observation", "search_fxt_observations"):
                source = f"EP observation metadata ({publication.config.observation_mode})"
            elif arguments.get("position") is not None:
                source = "supplied position"
            return publication.render(self.output_type, payload, source=source)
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


ActionT = TypeVar("ActionT", bound=str)


class ActionQuery(Record, Generic[ActionT, A]):
    action: ActionT
    query: A


@dataclass(frozen=True)
class ToolGroup:
    description: str
    actions: dict[str, str]
    inputs: TypeAdapter
    output: type[Record]

    def definition(self, name: str) -> types.Tool:
        schema = self.inputs.json_schema()
        schema["type"] = "object"
        schema.setdefault("required", ["action", "query"])
        schema.setdefault("properties", {
            "action": {"type": "string", "enum": list(self.actions)},
            "query": {"type": "object"},
        })
        return types.Tool(
            name=name,
            description=self.description,
            inputSchema=schema,
            outputSchema=_schema(self.output, mode="serialization"),
            annotations=types.ToolAnnotations(
                readOnlyHint=True, destructiveHint=False, idempotentHint=True,
            ),
        )


TOOL_GROUPS = {
    "get_ep_products": ToolGroup(
        "Discover EP products (inventory), list references (manifest), recheck one controlled "
        "product ID (metadata), or list and read authorized level-3 FITS (processed). "
        "Inventory takes one of target_name or obs_id. Use its selections to build an exact manifest query.",
        {
            "inventory": "get_data_inventory",
            "manifest": "get_data_product_reference",
            "metadata": "get_ep_product_metadata",
            "processed": "get_ep_processed_product",
        },
        TypeAdapter(Annotated[
            ActionQuery[Literal["inventory"], EPInventoryInput]
            | ActionQuery[Literal["manifest"], EPProductInput]
            | ActionQuery[Literal["metadata"], ProductMetadataQuery]
            | ActionQuery[Literal["processed"], ProcessedProduct],
            Field(discriminator="action"),
        ]),
        ToolReply[InventoryResult | EPSALookup | ProductManifestLookup | TDICRead],
    ),
    "get_ep_ta_reviews": ToolGroup(
        "Read previous human reviews for one WXT SO (history) or bulk latest decisions "
        "for up to 100 SO IDs (latest).",
        {"history": "get_ta_history", "latest": "get_latest_ta_decisions"},
        TypeAdapter(Annotated[
            ActionQuery[Literal["history"], TAHistory]
            | ActionQuery[Literal["latest"], LatestTA],
            Field(discriminator="action"),
        ]),
        ToolReply[TDICRead],
    ),
    "search_ep_fxt": ToolGroup(
        "Search FXT observation records and coverage (observations), or query actual "
        "catalogue measurements with flux fields and cursor pagination (measurements). "
        "Public coverage takes position, window, and optional page_size or cursor.",
        {"observations": "search_fxt_observations", "measurements": "search_measured_fxt_sources"},
        TypeAdapter(Annotated[
            ActionQuery[Literal["observations"], FXTSearchInput]
            | ActionQuery[Literal["measurements"], MeasuredFXT],
            Field(discriminator="action"),
        ]),
        ToolReply[FXTSearchResult | EPSALookup | TDICRead],
    ),
}
LEGACY_ACTIONS = frozenset(action for group in TOOL_GROUPS.values() for action in group.actions.values())

PUBLIC_TOOLS = frozenset({
    "check_ep_coverage",
    "get_data_inventory", "get_data_product_reference",
    "search_fxt_observations", "get_ep_observation",
    "search_ep_alerts", "get_ep_alerts",
    "validate_ep_measurements", "search_catalog_counterparts",
    "search_archive_evidence", "search_xray_counterparts",
    "get_historical_xray_constraints", "search_gcn_context",
    "assess_stellar_flare", "assess_agn", "vet_ep_candidate",
})
PUBLIC_GROUPS = {
    "get_ep_products": ToolGroup(
        "Start with inventory using target_name or obs_id. Set backend='astroquery' to find "
        "ObsIDs in ESA EPSA. EP inventory can filter by instrument, detector and version. "
        "Copy a confirmed manifest_queries entry into action='manifest'.",
        {"inventory": "get_data_inventory", "manifest": "get_data_product_reference"},
        TypeAdapter(Annotated[
            ActionQuery[Literal["inventory"], EPInventoryInput]
            | ActionQuery[Literal["manifest"], EPProductInput],
            Field(discriminator="action"),
        ]),
        ToolReply[InventoryResult | EPSALookup | ProductManifestLookup],
    ),
    "search_ep_fxt": ToolGroup(
        "Use observations with position, window and optional page_size or cursor for EP point "
        "coverage. Omit radius_arcsec with window. For an ESA FXT product cone search, set "
        "backend='astroquery' and use position and optional radius_arcsec without window.",
        {"observations": "search_fxt_observations"},
        TypeAdapter(ActionQuery[Literal["observations"], FXTSearchInput]),
        ToolReply[FXTSearchResult | EPSALookup],
    ),
}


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


def _marked_synthetic(value: object) -> bool:
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if item.get("synthetic") is True:
                return True
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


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


@dataclass
class ScienceTools:
    definitions: list[types.Tool]
    call: Callable[[str, dict[str, object]], Awaitable[types.CallToolResult]]
    read: Callable[[AnyUrl], Awaitable[list[ReadResourceContents]]]
    resources: Callable[[], Awaitable[list[types.Resource]]]
    templates: Callable[[], Awaitable[list[types.ResourceTemplate]]]
    live: LiveToolAccess | None
    discovery_definitions: list[types.Tool] | None = None


def build_tools(
    operations: Operations,
    publication: Publication,
    *,
    live: LiveToolAccess | None = None,
    fxt: LiveToolAccess | None = None,
    discovery: LiveToolAccess | None = None,
    unavailable: LiveEPAvailability = "disabled",
    local_snapshot: bool = True,
    secret: EPCredential | None = None,
) -> ScienceTools:
    async def processed(
        selected: Operations, args: ProcessedQuery
    ) -> Payload[TDICRead]:
        use_fxt = isinstance(args, MeasuredFXT) or (
            isinstance(args, ProcessedProduct) and args.instrument == "FXT"
        )
        if isinstance(args, (ProductMetadataQuery, ResolveTarget)):
            access = discovery or fxt
        else:
            access = fxt if use_fxt else discovery
        if access is None or selected is not access.operations:
            return Payload(None, status="unavailable", warnings=["TDIC authorization required."])
        try:
            result = await read_processed(access.provider, args)
        except LiveEPError as exc:
            access.record_failure(exc)
            return Payload(None, status="unavailable", warnings=[str(exc)])
        if result.native.get("truncated"):
            return Payload(result, status="partial", synthetic=result.synthetic,
                           warnings=["Only a subset of WXT observation packages was returned."])
        return Payload(result, status="ok" if result.native["data"] else "empty",
                       synthetic=result.synthetic)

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
        selected: Operations, args: CandidateDiscoveryInput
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
        "list_pipeline_no_match_history": Tool(
            "list_pipeline_no_match_history",
            "Read historical WXT/SY01 pipeline no_match records by UTC observation start "
            "in [start_time, end_time), up to 24 hours. Later reviews may differ.",
            NoMatchHistory, ToolReply[TDICRead], processed,
        ),
        "search_wxt_observations": Tool(
            "search_wxt_observations",
            "Read WXT pointing metadata by source_id or field intersection in arcseconds. "
            "Coverage alone supplies no detection or sensitivity. Check truncated and total.",
            WXTObservations, ToolReply[TDICRead], processed,
        ),
        "get_ep_measurement_history": Tool(
            "get_ep_measurement_history",
            "Collect live WXT history, TA, FXT first pages, per-row flux metadata and "
            "bounded level-3 numerical samples by candidate_id. Check gaps and association scope.",
            CandidateInput, ToolReply[TDICEvidence], Operations.measurement_history,
        ),
        "search_wxt_history": Tool(
            "search_wxt_history",
            "Search latest WXT detections in an arcsecond cone, optionally strictly before "
            "obs_time_before (timezone required). Empty does not establish an upper limit.",
            WXTHistory, ToolReply[TDICRead], processed,
        ),
        "get_ta_history": Tool(
            "get_ta_history",
            "Read scientific TA review history by WXT so_id. Native update_date lacks timezone. "
            "Use get_latest_ta_decisions for the latest human decision.",
            TAHistory, ToolReply[TDICRead], processed,
        ),
        "get_ep_first_observation": Tool(
            "get_ep_first_observation",
            "Read cached first observation by TDIC source_id. Flare/burst sources may use "
            "the first tagged observation. This does not establish physical onset.",
            FirstObservation, ToolReply[TDICRead], processed,
        ),
        "resolve_ep_target": Tool(
            "resolve_ep_target",
            "Resolve a target name through TDIC. Return a catalogue Source ID when supplied "
            "and distinguish proposal targets and coordinate-only results.",
            ResolveTarget, ToolReply[TDICRead], processed,
        ),
        "get_ep_product_metadata": Tool(
            "get_ep_product_metadata",
            "Recheck archive access and resolve one controlled product_id from a TDIC manifest. "
            "Returns metadata only.",
            ProductMetadataQuery, ToolReply[TDICRead], processed,
        ),
        "get_ep_processed_product": Tool(
            "get_ep_processed_product",
            "List authorized level-3 light curves, spectra or ARF/RMF responses by exact observation, detector "
            "and version (FXT HLver). Repeat with product_id from the same page to read "
            "numeric LC/PHA rows or response energy-axis summaries. Each call fetches the file anew. "
            "Matching these selectors alone cannot identify a source or flux fit.",
            ProcessedProduct, ToolReply[TDICRead], processed,
        ),
        "list_recent_wxt_detections": Tool(
            "list_recent_wxt_detections",
            "Read one authorized incremental WXT page. created_after filters ingestion time.",
            RecentWXT, ToolReply[TDICRead], processed,
        ),
        "get_latest_ta_decisions": Tool(
            "get_latest_ta_decisions",
            "Read latest human decisions for up to 100 SO IDs. Empty does not exclude review history.",
            LatestTA, ToolReply[TDICRead], processed,
        ),
        "search_measured_fxt_sources": Tool(
            "search_measured_fxt_sources",
            "Read one FXT detection page by source_id or J2000 degrees and radius_arcsec. "
            "Return native flux, errors and any measurement-specific metadata supplied by TDIC.",
            MeasuredFXT, ToolReply[TDICRead], processed,
        ),
        "get_ep_observation": Tool(
            "get_ep_observation",
            "Read authorized WXT source-observation detail by so_id. "
            "Use obs_id and detector for WXT version navigation. Use obs_id alone or "
            "backend='astroquery' for public ESA archive metadata for FXT or WXT.",
            EPObservationInput,
            ToolReply[ObservationDetailResult | EPSALookup],
            Operations.query_observation,
        ),
        "list_ep_transient_candidates": Tool(
            "list_ep_transient_candidates",
            "Query authorized WXT/SY01 candidate detections in a strict open UTC time window "
            "of up to three days, with an optional sky cone and exact TDIC review_type filter.",
            CandidateDiscoveryInput,
            ToolReply[CandidateDiscoveryResult],
            candidate_discovery,
        ),
        "search_ep_alerts": Tool(
            "search_ep_alerts",
            "Search a configured capture of public GCN EP/WXT Notices by trigger time, "
            "sky cone and dimensionless image_snr or rate_snr threshold.",
            EPAlertSearch,
            ToolReply[EPAlertUnavailable | ArchiveBatch[EventRecord]],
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
            "List processed EP snapshots. Time filtering and pagination apply to the local export.",
            CandidateListInput,
            ToolReply[CandidatePage],
            Operations.list_candidates,
        ),
        "get_ep_candidate": Tool(
            "get_ep_candidate",
            "Retrieve a processed EP detection by its local detection ID, including metadata and evidence.",
            CandidateInput,
            ToolReply[Observation],
            Operations.get_candidate,
        ),
        "validate_ep_measurements": Tool(
            "validate_ep_measurements",
            "Report EP measurement metadata, product references, consistency and optional public manifest lookup.",
            MeasurementValidationInput,
            ToolReply[MeasurementValidationSummary],
            measurement_report,
        ),
        "search_catalog_counterparts": Tool(
            "search_catalog_counterparts",
            "Rank SIMBAD, NED and Gaia positional hypotheses for one candidate, observation or explicit position.",
            AssociationInput,
            ToolReply[AssociationResult],
            Operations.catalogue,
        ),
        "search_archive_evidence": Tool(
            "search_archive_evidence",
            "Prefer this live NADC-first lookup for rosat_2rxs count rates, allwise magnitudes, alerts (window required; alert_from='atel' or 'gcn_circular' selects a source), or cached hiligt limit leads. Supply radius_arcsec except for hiligt. Check route and warnings. Direct GCN fallback provides time context only. Use get_historical_xray_constraints for formal limits.",
            ArchiveLookup,
            ToolReply[ArchiveEvidence],
            Operations.public_evidence,
        ),
        "search_xray_counterparts": Tool(
            "search_xray_counterparts",
            "Search ROSAT 2RXS and eROSITA DR1 Main cones for published X-ray detections.",
            XRayInput,
            ToolReply[ArchiveBatch[XRayMeasurement]],
            Operations.xray,
        ),
        "get_historical_xray_constraints": Tool(
            "get_historical_xray_constraints",
            "Collect HiLIGT and native X-ray measurements and separate pointing metadata.",
            HistoryInput,
            ToolReply[HistoricalInvestigation],
            Operations.history,
        ),
        "search_gcn_context": Tool(
            "search_gcn_context",
            "Search GCN Circulars by text or a submission-time window and return the page with its provenance.",
            GcnInput,
            ToolReply[ArchiveBatch[EventRecord]],
            Operations.gcn,
        ),
        "assess_stellar_flare": Tool(
            "assess_stellar_flare",
            "Retrieve a conditional stellar-flare assessment for an associated catalogue identifier.",
            AssessmentInput,
            ToolReply[AssessmentResult],
            Operations.stellar,
        ),
        "assess_agn": Tool(
            "assess_agn",
            "Retrieve AGN host and transient assessments with available AllWISE colours, quality flags and positional neighbours. Colours alone do not identify an AGN.",
            AssessmentInput,
            ToolReply[AssessmentResult],
            Operations.agn,
        ),
        "vet_ep_candidate": Tool(
            "vet_ep_candidate",
            "Investigate an EP candidate or supplied position. Live candidate_id queries include TDIC history, TA, FXT and processed product context alongside external archives.",
            VetInput,
            ToolReply[DossierSummary],
            Operations.vet,
        ),
        "screen_ep_candidates": Tool(
            "screen_ep_candidates",
            "Screen EP Galactic transient candidates for XRB-like / CV-like evidence using "
            "Bayesian counterpart matching and versioned YAML rules. Returns a ranked table "
            "with labels, scores, missing evidence and a stored JSON dossier per source. "
            "Use tdic_query for authorized WXT candidates, or a configured real offline dataset.",
            ScreenInput,
            ToolReply[ScreeningReport],
            Operations.screen_candidates,
        ),
    }
    public = publication.config.http_public_archives
    groups = PUBLIC_GROUPS if public else TOOL_GROUPS
    if public:
        tools = {name: tool for name, tool in tools.items() if name in PUBLIC_TOOLS}
    definitions = [tool.definition() for name, tool in tools.items() if name not in LEGACY_ACTIONS]
    if public:
        for definition in definitions:
            if definition.name in CANDIDATE_TOOLS:
                definition.description = (
                    f"{definition.description} For public sessions, use the supported "
                    "coordinates or observation input. Candidate IDs require authorization."
                )
            elif definition.name == "get_ep_observation":
                definition.description = (
                    "Use an ObsID for ESA metadata. For WXT use a CMOS detector from "
                    "check_ep_coverage and read navigation.all_versions. For FXT use "
                    "get_ep_products inventory for detector and selection version."
                )
    definitions.extend(group.definition(name) for name, group in groups.items())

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
        if _marked_synthetic(arguments):
            return publication.render(ToolReply[Record], Payload(
                None, status="invalid_input", warnings=["Synthetic input is disabled."]))
        group = groups.get(name)
        if group is not None:
            action, query = arguments.get("action"), arguments.get("query")
            warnings = []
            if not isinstance(action, str) or action not in group.actions:
                allowed = ", ".join(group.actions)
                field = "Missing action" if "action" not in arguments else "Invalid action"
                warnings.append(f"{field}. Choose one of {allowed}.")
            if not isinstance(query, dict):
                field = "Missing query" if "query" not in arguments else "Invalid query"
                warnings.append(f"{field}. Provide a JSON object with the selected action's parameters.")
            if arguments.keys() - {"action", "query"}:
                warnings.append("Put action parameters inside query. Only action and query belong at the top level.")
            if warnings or not isinstance(action, str) or not isinstance(query, dict):
                return publication.render(
                    ToolReply[Record],
                    Payload(None, status="invalid_input", warnings=warnings),
                )
            name, arguments = group.actions[action], query
        if public and (
            (name in CANDIDATE_TOOLS and arguments.get("candidate_id") is not None)
            or (name == "get_ep_observation" and arguments.get("so_id") is not None)
            or (
                name == "search_fxt_observations"
                and arguments.get("window") is None
                and arguments.get("backend") != "astroquery"
            )
        ):
            return publication.render(ToolReply[Record], Payload(
                None, status="unavailable",
                warnings=["This query requires a separate authorized MCP session."],
            ))
        if publication.config.archive_mode == "offline" and (
            arguments.get("backend") == "astroquery" or arguments.get("check_availability") is True
        ):
            return publication.render(ToolReply[Record], Payload(
                None, status="unavailable", warnings=["Live archive access is disabled."]))
        tool = tools.get(name)
        if tool is None:
            return publication.render(
                ToolReply[Record],
                Payload(None, status="invalid_input", warnings=["Unknown tool."]),
            )
        if name in {"resolve_ep_target", "get_ep_product_metadata"}:
            access = discovery or fxt
            if access is not None:
                return await tool.execute(arguments, access.operations, access.publication)
        if fxt is not None and (
            name == "search_measured_fxt_sources"
            or (name == "get_ep_processed_product" and arguments.get("instrument") == "FXT")
        ):
            return await tool.execute(arguments, fxt.operations, fxt.publication)
        if (
            name == "search_fxt_observations"
            and fxt is not None
            and arguments.get("window") is None
            and arguments.get("backend", "ep_openapi") == "ep_openapi"
        ):
            return await tool.execute(arguments, fxt.operations, fxt.publication)
        if discovery is not None and name == "screen_ep_candidates" and arguments.get("tdic_query") is not None:
            try:
                return await tool.execute(
                    arguments, discovery.operations, discovery.publication, live=discovery
                )
            except LiveEPError as exc:
                discovery.record_failure(exc)
                return discovery.publication.render(
                    ToolReply[ScreeningReport],
                    Payload(None, status="unavailable", synthetic=False, warnings=[
                        f"TDIC WXT screening requires active authorization ({exc.kind})."
                    ]),
                )
        if discovery is not None and (
            name in {
                "list_ep_transient_candidates", "list_recent_wxt_detections", "get_latest_ta_decisions",
                "get_ta_history", "get_ep_first_observation", "search_wxt_history",
                "search_wxt_observations", "list_pipeline_no_match_history",
                "get_ep_processed_product",
            }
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
        if needs_candidate and not local_snapshot:
            return publication.render(
                ToolReply[Record],
                Payload(None, status="unavailable", warnings=[
                    "No authorized EP snapshot is available in this mode."
                ]),
            )
        notice = (
            "Live EP candidate access is unavailable. This result uses the credential-free source."
            if needs_candidate and publication.config.ep_mode == "live"
            else None
        )
        return await tool.execute(arguments, operations, publication, notice=notice)

    async def list_resources() -> list[types.Resource]:
        return [
            types.Resource(
                uri=AnyUrl(CAPABILITIES_URI),
                name="EP capability availability",
                description="Credential-free services and current live candidate access.",
                mimeType="application/json",
            )
        ]

    async def templates() -> list[types.ResourceTemplate]:
        return [
            types.ResourceTemplate(
                uriTemplate=PREFIX + "{snapshot_id}",
                name="Detailed EP tool result",
                description="A complete JSON result retained by this connection.",
                mimeType="application/json",
            ),
            types.ResourceTemplate(
                uriTemplate=PREFIX + "{snapshot_id}/transfer/{part}",
                name="Bounded transfer of the complete EP result",
                description=(
                    "Start at details.transfer.first_uri. Follow next_uri until null. "
                    "Base64-decode each data segment, concatenate compressed bytes in order, "
                    "then zlib-decompress once to recover the original UTF-8 JSON."
                ),
                mimeType="application/json",
            ),
            types.ResourceTemplate(
                uriTemplate=PREFIX + "{snapshot_id}/pages/{page}",
                name="Detailed EP result page",
                description="Read bounded pages starting at 1. Concatenate text in page order to reconstruct the original JSON; next_uri links to the next page.",
                mimeType="application/json",
            ),
            types.ResourceTemplate(
                uriTemplate=PREFIX + "{snapshot_id}/chunks/{chunk}",
                name="Compressed EP result chunk",
                description="Read in order, decode each base64 segment and concatenate. The resulting zlib stream reproduces the full JSON after decompression.",
                mimeType="application/json",
            ),
        ]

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
        match = re.fullmatch(
            re.escape(PREFIX) + r"([0-9a-f]{32})(?:/(pages|chunks|transfer)/([1-9][0-9]{0,7}))?", str(uri)
        )

        def read_snapshot(store: ResultStore) -> str | None:
            if match is None:
                return None
            try:
                if match[2] == "transfer":
                    part = store.transfer_part(match[1], int(match[3]))
                    return json.dumps(part) if part is not None else None
                if match[2] == "chunks":
                    chunk = store.chunk(match[1], int(match[3]))
                    return json.dumps(chunk) if chunk is not None else None
                result = store.read(match[1])
                if result is not None and match[2] == "pages":
                    return json.dumps(result_page(result, match[1], int(match[3])), ensure_ascii=False)
                return result
            except ValueError as exc:
                raise McpError(types.ErrorData(code=types.INVALID_PARAMS, message=str(exc))) from exc

        payload = read_snapshot(publication.store)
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
                    payload = read_snapshot(protected.publication.store)
        if payload is None:
            raise McpError(
                types.ErrorData(
                    code=types.INVALID_PARAMS,
                    message="Result reference is unavailable.",
                )
            )
        return [ReadResourceContents(content=payload, mime_type="application/json")]

    discovery_definitions = [_discovery_tool(tool) for tool in definitions] if public else None
    return ScienceTools(
        definitions, call_tool, read_resource, list_resources, templates, live,
        discovery_definitions=discovery_definitions,
    )


