"""Register explicit MCP schemas and bound serialized tool responses."""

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

from ep_mcp.config import ServerConfig
from ep_mcp.models import Record
from ep_mcp.models.archive import EventRecord, XRayMeasurement
from ep_mcp.models.observation import Observation
from ep_mcp.repositories.results import PREFIX, ResultStore
from ep_mcp.services.association import AssociationResult
from ep_mcp.services.history import HistoricalInvestigation
from ep_mcp.services.assessment import CandidateDossier
from ep_mcp.services.candidate_investigation import InvestigationInputError
from ep_mcp.tools.operations import Operations, Payload
from ep_mcp.tools.schemas import (
    ArchiveBatch,
    ArchiveOutcome,
    AssessmentInput,
    AssessmentResult,
    AssociationInput,
    CandidateInput,
    CandidateListInput,
    CandidatePage,
    DossierSummary,
    GcnInput,
    HistoryInput,
    ReplyStatus,
    ResultReference,
    ResultT,
    ToolReply,
    VetInput,
    XRayInput,
)

LOGGER = logging.getLogger(__name__)
INLINE_BYTES = 24 * 1024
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

    def render(
        self, result_type: type[ToolReply[ResultT]], payload: Payload[ResultT]
    ) -> types.CallToolResult:
        reply = result_type(
            request_id=uuid4().hex,
            ep_mode=self.config.ep_mode,
            archive_mode=self.config.archive_mode,
            status=payload.status
            or _status(payload.outcomes, has_result=payload.result is not None),
            synthetic=self.synthetic_ep
            or self.config.archive_mode == "fixture"
            or payload.synthetic,
            result=payload.result,
            warnings=payload.warnings,
            provider_outcomes=payload.outcomes,
        )
        if payload.details:
            self._reference(reply, payload.details)
        if len(reply.model_dump_json().encode("utf-8")) > INLINE_BYTES:
            if (
                reply.details is None
                and payload.result is not None
                and payload.details is None
            ):
                self._reference(reply, payload.result)
            reply.result = None
            reply.warnings.append(
                "Inline response limit exceeded. See details when available."
            )
            if len(reply.model_dump_json().encode("utf-8")) > INLINE_BYTES:
                reply.warnings.append(
                    "Provider diagnostics were shortened in this reply."
                )
                for outcome in reply.provider_outcomes:
                    outcome.warnings = ()
                    outcome.endpoint = None
                    outcome.outcome = outcome.outcome.model_copy(
                        update={"query": {}, "detail": None}
                    )
        return types.CallToolResult(
            isError=reply.status in ("invalid_input", "error"),
            content=[types.TextContent(type="text", text=reply.model_dump_json())],
            structuredContent=reply.model_dump(mode="json"),
        )

    def _reference(self, reply: ToolReply[ResultT], result: Record) -> None:
        payload = (
            result.canonical_json()
            if isinstance(result, CandidateDossier)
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
        self, arguments: dict[str, object], publication: Publication
    ) -> types.CallToolResult: ...


@dataclass(frozen=True)
class Tool(Generic[A, ResultT]):
    name: str
    description: str
    input_type: type[A]
    output_type: type[ToolReply[ResultT]]
    run: Callable[[A], Awaitable[Payload[ResultT]]]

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
        self, arguments: dict[str, object], publication: Publication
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
            return publication.render(self.output_type, await self.run(input_value))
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


def register_tools(
    server: Server[object, types.ClientRequest],
    operations: Operations,
    publication: Publication,
) -> None:
    tools: dict[str, RegisteredTool] = {
        "list_ep_candidates": Tool(
            "list_ep_candidates",
            "List processed EP snapshots. Time filtering and pagination apply to the local export.",
            CandidateListInput,
            ToolReply[CandidatePage],
            operations.list_candidates,
        ),
        "get_ep_candidate": Tool(
            "get_ep_candidate",
            "Retrieve a processed EP detection by its local detection ID, including metadata and evidence.",
            CandidateInput,
            ToolReply[Observation],
            operations.get_candidate,
        ),
        "search_catalog_counterparts": Tool(
            "search_catalog_counterparts",
            "Rank SIMBAD, NED and Gaia positional hypotheses for one candidate, observation or explicit position.",
            AssociationInput,
            ToolReply[AssociationResult],
            operations.catalogue,
        ),
        "search_xray_counterparts": Tool(
            "search_xray_counterparts",
            "Search ROSAT 2RXS and eROSITA DR1 Main cones for published X-ray detections.",
            XRayInput,
            ToolReply[ArchiveBatch[XRayMeasurement]],
            operations.xray,
        ),
        "get_historical_xray_constraints": Tool(
            "get_historical_xray_constraints",
            "Collect HiLIGT and native X-ray measurements and separate pointing metadata.",
            HistoryInput,
            ToolReply[HistoricalInvestigation],
            operations.history,
        ),
        "search_gcn_context": Tool(
            "search_gcn_context",
            "Search GCN Circulars by text or a submission-time window and return the page with its provenance.",
            GcnInput,
            ToolReply[ArchiveBatch[EventRecord]],
            operations.gcn,
        ),
        "assess_stellar_flare": Tool(
            "assess_stellar_flare",
            "Retrieve a conditional stellar-flare assessment for an associated catalogue identifier.",
            AssessmentInput,
            ToolReply[AssessmentResult],
            operations.stellar,
        ),
        "assess_agn": Tool(
            "assess_agn",
            "Retrieve separate AGN host and transient assessments for an associated catalogue identifier.",
            AssessmentInput,
            ToolReply[AssessmentResult],
            operations.agn,
        ),
        "vet_ep_candidate": Tool(
            "vet_ep_candidate",
            "Investigate an EP candidate or supplied position and generate a detailed JSON evidence dossier.",
            VetInput,
            ToolReply[DossierSummary],
            operations.vet,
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
        tool = tools.get(name)
        if tool is None:
            return publication.render(
                ToolReply[Record],
                Payload(None, status="invalid_input", warnings=["Unknown tool."]),
            )
        return await tool.execute(arguments, publication)

    @server.list_resources()  # type: ignore[no-untyped-call, untyped-decorator]
    async def list_resources() -> list[types.Resource]:
        return []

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
        match = re.fullmatch(re.escape(PREFIX) + r"([0-9a-f]{32})", str(uri))
        payload = publication.store.read(match[1]) if match else None
        if payload is None:
            raise McpError(
                types.ErrorData(
                    code=types.INVALID_PARAMS,
                    message="Result reference is unavailable.",
                )
            )
        return [ReadResourceContents(content=payload, mime_type="application/json")]
