"""Input and output contracts for the runnable MCP server."""

import hashlib
from collections.abc import Sequence
from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import (
    AwareDatetime,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from ep_mcp.models import Digest, EnergyBand, ProviderOutcome, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    ArchiveRecord,
    EquatorialPosition,
    TimeWindow,
)
from ep_mcp.models.measurement_report import ValidationOutcome
from ep_mcp.models.observation import DetectionLocalization, Identity, Observation
from ep_mcp.services.assessment import Hypothesis, Triage
from ep_mcp.services.association import BackgroundDensity, SearchPolicy
from ep_mcp.services.candidate_investigation import (
    CandidateInvestigation,
    InvestigationExecution,
)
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


class CandidateListInput(Record):
    # 候选体约 500 字节/条，单次回复上限 24 KB，因此默认取小页，避免超限退化成资源
    limit: Annotated[int, Field(ge=1, le=50, strict=True)] = 5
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

    @model_validator(mode="after")
    def one_target(self) -> Self:
        if (self.candidate_id is None) == (self.observation is None):
            raise ValueError("Supply one candidate_id or observation.")
        return self


class SearchInput(SearchPolicy):
    radius_override_arcsec: Radius | None = Field(default=None, description="Search radius in arcseconds. Required together with an explicit position. When the caller provides no positional error, choose a conservative value and justify it in `rationale`.")
    padding_arcsec: Annotated[float, Field(ge=0, le=3600, strict=True)] = 0
    rationale: SearchText = Field(description="Why this frame and radius were chosen. Required whenever an explicit position or a radius override is supplied.")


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
    gcn: GcnInput | None = None
    history_counterpart_id: Identifier | None = None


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


class ArchiveBatch(Record, Generic[ItemT]):
    queries: list[ArchiveQueryResult[ItemT]]


class DossierSummary(Record):
    candidate: CandidateSummary
    policy: str
    triage: Triage
    counterpart_count: int
    hypothesis_count: int
    history_group_count: int
    limitations: list[str]
    execution: InvestigationExecution
    dossier_sha256: Digest

    @classmethod
    def from_investigation(cls, run: CandidateInvestigation) -> Self:
        dossier = run.dossier
        return cls(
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


class ResultReference(Record):
    snapshot_id: SnapshotId
    uri: str
    media_type: Literal["application/json"] = "application/json"


class ToolReply(Record, Generic[ResultT]):
    schema_version: Literal["1"] = "1"
    request_id: str
    status: ReplyStatus
    ep_mode: Literal["fixture", "offline", "live"]
    archive_mode: Literal["fixture", "offline", "live"]
    synthetic: bool
    result: ResultT | None = None
    details: ResultReference | None = None
    warnings: list[str] = Field(default_factory=list)
    provider_outcomes: list[ArchiveOutcome] = Field(default_factory=list)
