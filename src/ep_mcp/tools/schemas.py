"""Input and output contracts for the runnable MCP server."""

import hashlib
from collections.abc import Sequence
from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import (
    AwareDatetime,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from ep_mcp.models.tdic import TDICSummary
from ep_mcp.models import Digest, EnergyBand, Provenance, ProviderOutcome, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    ArchiveRecord,
    Cone,
    EquatorialPosition,
    TimeWindow,
)
from ep_mcp.models.ep_api import (
    PRODUCT_MANIFEST_SELECTORS,
    PRODUCT_TYPES_BY_SELECTION,
    CandidateQuery,
    LiveEPAvailability,
    LiveEPErrorKind,
    ProductReferenceQuery,
)
from ep_mcp.models.ep_observations import FXTSearchQuery, ObservationDetailQuery
from ep_mcp.models.measurement_report import ValidationOutcome
from ep_mcp.models.observation import DetectionLocalization, Identity, NativeID, Observation
from ep_mcp.models.screening import Label
from ep_mcp.services.assessment import Hypothesis, Triage
from ep_mcp.services.association import BackgroundDensity, SearchPolicy
from ep_mcp.services.candidate_investigation import (
    CandidateInvestigation,
    InvestigationExecution,
)
from ep_mcp.services.data_inventory import InventoryQuery
from ep_mcp.services.investigation import EventSearch

Identifier = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=160, pattern=r"^\S(?:[^\x00-\x1f\x7f]*\S)?$"
    ),
]
SearchText = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=256, pattern=r"^\S(?:[^\x00-\x1f\x7f]*\S)?$"
    ),
]
SnapshotId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Radius = Annotated[float, Field(gt=0, le=3600, strict=True)]
ResultT = TypeVar("ResultT", bound=Record)
ItemT = TypeVar("ItemT", bound=ArchiveRecord)
ReplyStatus = Literal["ok", "empty", "partial", "unavailable", "invalid_input", "error"]
TOOL_ERROR_STATUSES = frozenset({"unavailable", "invalid_input", "error", "denied"})


class EPQueryBackend(Record):
    backend: Literal["ep_openapi", "astroquery"] = Field(
        default="ep_openapi",
        exclude=True,
        description="Select astroquery for a live, anonymous ESA EPSA product metadata query.",
    )


class EPInventoryInput(InventoryQuery, EPQueryBackend):
    pass


class EPProductInput(ProductReferenceQuery, EPQueryBackend):
    model_config = ConfigDict(json_schema_extra={
        "if": {"properties": {"backend": {"const": "ep_openapi"}}},
        "then": {
            "required": list(PRODUCT_MANIFEST_SELECTORS),
            "properties": {"version": {"type": "string"}},
            "oneOf": [
                {"properties": {
                    "instrument": {"const": instrument},
                    "level": {"const": level},
                    "detnam": (
                        {"enum": ["FXTA", "FXTB"]} if instrument == "FXT"
                        else {"type": "string", "pattern": r"^CMOS[0-9]{1,2}$"}
                    ),
                    "product_type": {"enum": sorted(types)},
                }}
                for (instrument, level), types in PRODUCT_TYPES_BY_SELECTION.items()
            ],
        },
        "else": {"properties": {"cursor": {"type": "null"}}},
    })

    @model_validator(mode="before")
    @classmethod
    def require_manifest_selectors(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        backend = data.get("backend", "ep_openapi")
        if backend not in ("ep_openapi", "astroquery"):
            return data
        fields = ("obs_id", *PRODUCT_MANIFEST_SELECTORS) if backend == "ep_openapi" else ("obs_id",)
        missing = [f"query.{field}" for field in fields if data.get(field) is None]
        if missing:
            message = f"Missing required manifest fields: {', '.join(missing)}."
            if backend == "ep_openapi":
                message += (
                    " Start with action='inventory' and an obs_id or target_name. "
                    "Copy the selector combination from a matching selection or table row."
                )
            raise ValueError(message)
        return data


class FXTSearchInput(FXTSearchQuery, EPQueryBackend):
    model_config = ConfigDict(json_schema_extra={
        "oneOf": [
            {
                "required": ["position", "window"],
                "properties": {
                    "position": {"type": "object"},
                    "window": {"type": "object"},
                    "backend": {"const": "ep_openapi"},
                    **{key: {"type": "null"} for key in ("source_id", "radius_arcsec", "limit")},
                },
            },
            {
                "required": ["position"],
                "properties": {
                    "position": {"type": "object"},
                    **{key: {"type": "null"} for key in ("source_id", "window", "page_size", "cursor")},
                },
            },
            {
                "required": ["source_id"],
                "properties": {
                    "source_id": {"type": "integer"},
                    "backend": {"const": "ep_openapi"},
                    **{key: {"type": "null"} for key in (
                        "position", "window", "radius_arcsec", "page_size", "cursor",
                    )},
                },
            },
        ],
    })


class EPObservationInput(ObservationDetailQuery, EPQueryBackend):
    pass


class CandidateListInput(Record):
    limit: Annotated[int, Field(ge=1, le=50, strict=True)] = 10
    cursor: (
        Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,8})$")] | None
    ) = None
    window: TimeWindow | None = None


class CandidateInput(Record):
    candidate_id: Identifier


class MeasurementValidationInput(Record):
    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [
                {"required": [key], "properties": {key: {"type": kind}}}
                for key, kind in (("candidate_id", "string"), ("observation", "object"))
            ]
        }
    )

    candidate_id: Identifier | None = None
    observation: Observation | None = None
    check_availability: bool = False
    product_manifest: ProductReferenceQuery | None = Field(
        default=None,
        description="Optionally look up one exact public manifest page for the same observation.",
    )

    @model_validator(mode="after")
    def one_target(self) -> Self:
        if (self.candidate_id is None) == (self.observation is None):
            raise ValueError("Supply one candidate_id or observation.")
        return self


class SearchInput(SearchPolicy):
    radius_override_arcsec: Radius | None = None
    padding_arcsec: Annotated[float, Field(ge=0, le=3600, strict=True)] = 0
    rationale: SearchText


class AssociationInput(Record):
    model_config = ConfigDict(
        json_schema_extra={
            "if": {"required": ["position"], "properties": {"position": {"type": "object"}}},
            "then": {
                "required": ["search"],
                "properties": {
                    "search": {
                        "type": "object",
                        "required": ["radius_override_arcsec"],
                        "properties": {"radius_override_arcsec": {"type": "number"}},
                    }
                },
            },
            "oneOf": [
                {"required": [key], "properties": {key: {"type": kind}}}
                for key, kind in (
                    ("candidate_id", "string"),
                    ("observation", "object"),
                    ("position", "object"),
                )
            ],
        }
    )

    candidate_id: Identifier | None = None
    observation: Observation | None = None
    position: EquatorialPosition | None = Field(
        default=None,
        description="Requires search.radius_override_arcsec and a matching search.frame. "
        "An explicit position has no EP candidate ID.",
    )
    search: SearchInput | None = None
    background: BackgroundDensity | None = None

    @model_validator(mode="after")
    def one_target(self) -> Self:
        if (
            sum(
                value is not None
                for value in (self.candidate_id, self.observation, self.position)
            )
            != 1
        ):
            raise ValueError("supply one candidate_id, observation or position")
        if self.position and (
            self.search is None
            or self.search.radius_override_arcsec is None
            or self.search.frame != self.position.frame
        ):
            raise ValueError(
                "an explicit position requires a radius and matching search frame"
            )
        return self


class XRayInput(Record):
    position: EquatorialPosition
    radius_arcsec: Radius


class HistoryInput(XRayInput):
    window: TimeWindow | None = Field(
        default=None,
        description="Restrict to this time window. Providers without verified time filtering report unsupported.",
    )
    target_band: EnergyBand | None = None


class GcnInput(EventSearch):
    model_config = ConfigDict(
        json_schema_extra={
            "anyOf": [
                {"required": ["name"], "properties": {"name": {"type": "string"}}},
                {"required": ["window"], "properties": {"window": {"type": "object"}}},
            ],
        }
    )

    name: SearchText | None = None
    window: TimeWindow | None = None
    cursor: (
        Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}:[1-9][0-9]{0,8}$")]
        | None
    ) = None

    @model_validator(mode="after")
    def has_query(self) -> Self:
        if self.name is None and self.window is None:
            raise ValueError("supply a name or circular submission window")
        return self


class VetInput(AssociationInput):
    allwise_radius_arcsec: Annotated[float, Field(gt=0,le=30,strict=True,
        description="AllWISE neighbourhood around each catalogue position, not a containment radius.")] = 3.0
    gcn: GcnInput | None = None
    history_counterpart_id: Identifier | None = None


class ScreenInput(Record):
    tdic_query: CandidateQuery | None = Field(
        default=None, description="Authorized WXT discovery window and optional cone."
    )
    batch_size: int = Field(
        default=5, ge=1, le=8, description="Maximum TDIC rows to assess before ranking."
    )
    candidate_ids: list[Identifier] | None = Field(
        default=None,
        max_length=100,
        description="Restrict screening to these Demo C candidate IDs. Omit to screen the full dataset.",
    )
    labels: list[Label] | None = Field(
        default=None,
        description="Keep only these verdict labels (for example XRB-like, CV-like, insufficient).",
    )
    minimum_score: float | None = Field(
        default=None,
        description="Keep only candidates whose winning type score is at least this value.",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        le=100,
        description="Keep only the top ranked candidates after filtering.",
    )


class AssessmentInput(CandidateInput):
    counterpart_id: Identifier
    snapshot_id: SnapshotId | None = None
    search: SearchInput | None = None

    @model_validator(mode="after")
    def one_search(self) -> Self:
        if self.snapshot_id and self.search:
            raise ValueError("a snapshot already defines the search")
        return self


class CandidateSummary(Record):
    identity: Identity
    localization: DetectionLocalization
    observed_at: AwareDatetime | None
    evidence_id: str
    release: str
    synthetic: bool
    quarantined: bool

    @classmethod
    def from_observation(cls, obs: Observation) -> Self:
        return cls(
            identity=obs.identity,
            localization=obs.localization,
            observed_at=obs.timing.obs_time,
            evidence_id=obs.provenance.evidence_id,
            release=obs.provenance.context.release,
            synthetic=obs.provenance.context.synthetic,
            quarantined=obs.provenance.quarantined,
        )


class CandidatePage(Record):
    items: list[CandidateSummary]
    next_cursor: str | None


class NativeCandidateIdentity(Record):
    id: NativeID | None = None
    source_id: NativeID | None = None
    so_id: NativeID | None = None
    obs_id: str | None = None


def _native_identifier(value: JsonValue) -> NativeID | None:
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


# NotebookQuickToolSO.properties in the pinned EP OpenAPI contract.
QUICK_TOOL_FIELDS = (
    "classification",
    "dec",
    "detnam",
    "ep_name",
    "exp_time",
    "flux",
    "id",
    "obs_id",
    "obs_time",
    "pos_err",
    "ra",
    "records",
    "significance",
    "source_id",
    "type",
    "url",
    "version",
)


class TransientCandidateSummary(Record):
    identity: NativeCandidateIdentity
    position: EquatorialPosition | None
    observed_at: AwareDatetime | None
    detnam: str | None
    version: str | None
    evidence_id: str
    row_locator: str
    quarantined: bool
    quick_tool_fields: dict[str, JsonValue] = Field(
        default_factory=dict,
        description=(
            "Declared NotebookQuickToolSO fields present in the EP response. "
            "Values retain their native representation. pos_err is in arcsec, "
            "exp_time is in seconds, and flux is the upstream display value."
        ),
    )

    @classmethod
    def from_observation(cls, obs: Observation) -> Self:
        native = obs.provenance.payload
        loc = obs.localization
        evidence = obs.provenance.api
        assert evidence is not None
        return cls(
            identity=NativeCandidateIdentity(
                id=_native_identifier(native.get("id")),
                source_id=_native_identifier(native.get("source_id")),
                so_id=_native_identifier(native.get("so_id")),
                obs_id=obs.identity.obs_id,
            ),
            position=(
                EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000")
                if loc.ra is not None and loc.dec is not None
                else None
            ),
            observed_at=obs.timing.obs_time,
            detnam=obs.pipeline.detnam,
            version=obs.pipeline.version,
            evidence_id=obs.provenance.evidence_id,
            row_locator=evidence.field_locator,
            quarantined=obs.provenance.quarantined,
            quick_tool_fields={key: native[key] for key in QUICK_TOOL_FIELDS if key in native},
        )


class CandidateDiscoveryInput(CandidateQuery):
    review_type: Annotated[str, StringConstraints(min_length=1, max_length=80)] | None = Field(
        default=None,
        description="Exact TDIC quick-tool type, applied locally to the authorized result.",
    )


class CandidateDiscoveryResult(Record):
    query: CandidateDiscoveryInput
    access_state: LiveEPAvailability
    access_scope: Literal["authorized"] | None = None
    release: str | None = None
    synthetic: bool = False
    max_window_days: Literal[3] = 3
    interval: Literal["open"] = "open"
    pagination_supported: Literal[False] = False
    next_cursor: None = None
    upstream_status: int | None = None
    error_kind: LiveEPErrorKind | None = None
    truncated: bool | None = None
    submitted_cone: Cone | None = None
    provenance: Provenance | None = None
    upstream_count: int | None = None
    returned_count: int | None = None
    quarantined_count: int | None = None
    missing_time_count: int | None = None
    items: list[TransientCandidateSummary] | None = None


class ArchiveBatch(Record, Generic[ItemT]):
    queries: list[ArchiveQueryResult[ItemT]]


class HistoricalFluxSummary(Record):
    provider: str
    release: str | None
    mission: str | None
    kind: Literal["detection", "upper_limit"]
    value: float
    unit: str
    band: EnergyBand | None
    confidence: float | None
    confidence_convention: str | None
    spectral_model: str | None
    absorption: str | None
    evidence_id: str


class DossierSummary(Record):
    tdic: TDICSummary | None = None
    historical_flux_examples: list[HistoricalFluxSummary] = Field(default_factory=list, max_length=12)
    historical_flux_count: int = 0
    allwise_linked_groups: int | None = None
    allwise_count: int | None = None
    allwise_route: str | None = None
    allwise_status: str | None = None
    candidate: CandidateSummary
    policy: str
    triage: Triage
    counterpart_count: int
    hypothesis_count: int
    history_group_count: int
    limitations: list[str]
    execution: InvestigationExecution
    dossier_sha256: Digest
    description: str | None = Field(
        default=None,
        description="Completed and incomplete archive queries with reasons when vetting is partial.",
    )

    @classmethod
    def from_investigation(cls, run: CandidateInvestigation) -> Self:
        dossier = run.dossier
        fluxes = [
            HistoricalFluxSummary(
                provider=query.outcome.provider, release=query.outcome.release,
                mission=row.mission, kind=row.kind, value=row.measurement.value,
                unit=row.measurement.unit, band=row.band, confidence=row.confidence,
                confidence_convention=row.confidence_convention,
                spectral_model=row.spectral_model, absorption=row.absorption,
                evidence_id=row.provenance[0].evidence_id,
            )
            for query in (dossier.history.measurements if dossier.history else [])
            for row in query.items
            if row.quantity == "energy_flux" and row.provenance
        ]
        return cls(
            tdic=dossier.tdic.summary if dossier.tdic else None,
            historical_flux_examples=fluxes[:12],
            historical_flux_count=len(fluxes),
            allwise_linked_groups=dossier.infrared.linked_groups if dossier.infrared and dossier.allwise and dossier.allwise.status!="unavailable" else None,
            allwise_count=len(dossier.allwise.records) if dossier.allwise and dossier.allwise.status!="unavailable" else None,
            allwise_route=dossier.allwise.route if dossier.allwise else None,
            allwise_status=dossier.allwise.status if dossier.allwise else None,
            candidate=CandidateSummary.from_observation(
                dossier.association.observation
            ),
            policy=dossier.policy,
            triage=dossier.triage,
            counterpart_count=len(dossier.association.alternatives),
            hypothesis_count=len(dossier.hypotheses),
            history_group_count=len(dossier.history.groups) if dossier.history else 0,
            limitations=dossier.limitations,
            execution=run.execution,
            dossier_sha256=hashlib.sha256(
                dossier.canonical_json().encode("utf-8")
            ).hexdigest(),
        )


class MeasurementValidationSummary(Record):
    candidate_id: str | None
    outcome: ValidationOutcome
    report_sha256: Digest


class AssessmentResult(Record):
    policy: str
    observation: Observation
    flux_band: EnergyBand | None
    hypothesis: Hypothesis
    association_assumptions: tuple[str, ...]
    limitations: list[str]


class ArchiveOutcome(Record):
    request_id: str
    outcome: ProviderOutcome
    endpoint: str | None
    returned_count: int
    total_count: int | None
    warnings: tuple[str, ...]
    query_complete: bool
    truncated: bool
    next_cursor: str | None


def archive_outcomes(
    queries: Sequence[ArchiveQueryResult[ItemT]],
) -> list[ArchiveOutcome]:
    return [
        ArchiveOutcome(
            request_id=query.request_id,
            outcome=query.outcome,
            endpoint=query.endpoint,
            returned_count=query.returned_count,
            total_count=query.total_count,
            warnings=query.warnings,
            query_complete=query.query_complete,
            truncated=query.truncated,
            next_cursor=query.next_cursor,
        )
        for query in queries
    ]


class ResultTransfer(Record):
    """Bounded transfer of the original UTF-8 JSON snapshot."""

    first_uri: str = Field(description="Start here with resources/read and follow next_uri until null.")
    part_count: Annotated[int, Field(ge=1)]
    encoding: Literal["zlib+base64"] = "zlib+base64"
    compressed_bytes: Annotated[int, Field(ge=1)]
    uncompressed_bytes: Annotated[int, Field(ge=1)]
    sha256: Digest
    compressed_sha256: Digest


class ResultReference(Record):
    snapshot_id: SnapshotId
    uri: str
    media_type: Literal["application/json"] = "application/json"
    page_count: int = 1
    first_page_uri: str | None = None
    chunk_count: int | None = None
    first_chunk_uri: str | None = None
    transfer: ResultTransfer | None = Field(
        default=None, description="Preferred bounded transfer. Read first_uri and follow next_uri.",
    )


class ToolReply(Record, Generic[ResultT]):
    schema_version: Literal["1"] = "1"
    request_id: str
    status: ReplyStatus
    ep_mode: Literal["fixture", "offline", "live"]
    archive_mode: Literal["fixture", "offline", "live"]
    configured_ep_mode: Literal["offline", "live"] | None = None
    data_sources: list[str] = Field(default_factory=list)
    synthetic: bool
    result: ResultT | None = None
    details: ResultReference | None = None
    warnings: list[str] = Field(default_factory=list)
    provider_outcomes: list[ArchiveOutcome] = Field(default_factory=list)
