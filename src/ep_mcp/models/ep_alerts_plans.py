"""Provisional EP alert and planning interfaces, independent of any wire format."""

from datetime import UTC
from typing import Annotated, Generic, Literal, Protocol, Self, TypeVar

from pydantic import AwareDatetime, ConfigDict, Field, model_validator

from ep_mcp.models import Epoch, Probability, Provenance, Record, Text
from ep_mcp.models.archive import Cone, EquatorialPosition, Frame, NativeQuantity, TimeWindow
from ep_mcp.models.ep_coverage import Instrument
from ep_mcp.models.observation import NativeID, Nonnegative


class AlertErrorEllipse(Record):
    semimajor_arcsec: Nonnegative
    semiminor_arcsec: Nonnegative
    position_angle_deg: float | None = None

    @model_validator(mode="after")
    def ordered_axes(self) -> Self:
        if self.semiminor_arcsec > self.semimajor_arcsec:
            raise ValueError("The minor axis exceeds the major axis.")
        return self


class AlertUncertainty(Record):
    radius_arcsec: Nonnegative | None = None
    ellipse: AlertErrorEllipse | None = None
    containment_probability: Probability | None = None
    systematic_included: bool | None = None
    reported_radius: Nonnegative | None = None
    reported_unit: Literal["deg", "arcmin", "arcsec"] | None = None
    reported_qualifier: Text | None = None


class AlertSignificance(Record):
    value: float
    metric: Text | None = None
    definition: Text | None = None
    unit: Text | None = None


class AlertSignificanceThreshold(Record):
    """A minimum in one explicitly named statistic and definition."""

    minimum: float
    metric: Text
    definition: Text
    unit: Text | None = None


class _AlertRecord(Record):
    event_id: Text | None = None
    trigger_ids: tuple[Text, ...] = ()
    obs_id: Text | None = None
    revision: NativeID | None = None
    trigger_epoch: Epoch | None = None
    issued_epoch: Epoch | None = None
    uncertainty: AlertUncertainty | None = None
    significance: AlertSignificance | None = None
    provenance: Provenance | None = None
    synthetic: bool


class EPAlert(_AlertRecord):
    position: EquatorialPosition | None = None


class ReportedAlertPosition(Record):
    ra_deg: Annotated[float, Field(ge=0, lt=360)]
    dec_deg: Annotated[float, Field(ge=-90, le=90)]
    frame: Frame | None = None


class EPAlertSearch(Record):
    window: TimeWindow | None = None
    cone: Cone | None = None
    significance: AlertSignificanceThreshold | None = None


class EPAlertByObservation(Record):
    obs_id: Text


AlertSource = Literal["gcn", "atel", "ep_fxt"]
AlertSelector = Annotated[
    str, Field(min_length=1, max_length=120, pattern=r"^\S(?:[^\r\n]*\S)?$")
]


class EPAlertLookup(Record):
    model_config = ConfigDict(
        json_schema_extra={
            "anyOf": [
                {"required": ["name"], "properties": {"name": {"type": "string"}}},
                {
                    "required": ["atel_publication_id"],
                    "properties": {"atel_publication_id": {"type": "integer"}},
                },
                {"required": ["obs_id"], "properties": {"obs_id": {"type": "string"}}},
                {
                    "required": ["so_id"],
                    "properties": {"so_id": {"type": ["string", "integer"]}},
                },
                {
                    "required": ["id"],
                    "properties": {"id": {"type": ["string", "integer"]}},
                },
                {"required": ["window"], "properties": {"window": {"type": "object"}}},
            ]
        }
    )

    name: AlertSelector | None = None
    atel_publication_id: Annotated[int, Field(ge=1, le=999_999_999)] | None = Field(
        default=None, description="Known ATel Telegram number for direct publication lookup."
    )
    obs_id: Annotated[AlertSelector, Field(pattern=r"^[0-9]{11}$")] | None = None
    so_id: NativeID | None = None
    id: NativeID | None = None
    window: TimeWindow | None = Field(
        default=None, description="Inclusive publication-time range."
    )
    sources: Annotated[tuple[AlertSource, ...], Field(min_length=1, max_length=3)] = (
        "gcn",
        "atel",
    )
    gcn_cursor: Annotated[str, Field(max_length=100)] | None = None

    @model_validator(mode="after")
    def bounded_search(self) -> Self:
        if all(
            value is None
            for value in (
                self.name, self.obs_id, self.so_id, self.id, self.window, self.atel_publication_id
            )
        ):
            raise ValueError("Supply an identifier or a publication window.")
        if self.atel_publication_id is not None:
            if "sources" not in self.model_fields_set:
                self.sources = ("atel",)
            if "atel" not in self.sources:
                raise ValueError("An ATel publication number requires the ATel source.")
            if "gcn" in self.sources and all(
                value is None for value in (self.name, self.obs_id, self.so_id, self.id, self.window)
            ):
                raise ValueError("GCN requires a target selector or a publication window.")
        if len(set(self.sources)) != len(self.sources):
            raise ValueError("Each source may be selected once.")
        if self.window is not None:
            try:
                self.window.start.astimezone(UTC)
                self.window.end.astimezone(UTC)
            except OverflowError as exc:
                raise ValueError("Publication window is outside the supported UTC calendar.") from exc
        if self.gcn_cursor is not None and "gcn" not in self.sources:
            raise ValueError("GCN continuation requires the GCN source.")
        if self.name is not None and not self.name.isprintable():
            raise ValueError("The name must contain printable characters.")
        for value in (self.so_id, self.id):
            if value is not None and (
                len(str(value)) > 120 or not str(value).isalnum()
            ):
                raise ValueError(
                    "EP IDs must be alphanumeric and at most 120 characters."
                )
        return self


class ReportedSignalToNoise(Record):
    value: Nonnegative
    unit: Literal["dimensionless"] = "dimensionless"
    approximate: bool


class PublishedEPAlert(_AlertRecord):
    model_config = ConfigDict(serialize_by_alias=True)

    source: AlertSource
    publication_id: Text
    subject: Text
    position: ReportedAlertPosition | None = None
    observation_start: Epoch | None = None
    net_exposure: NativeQuantity | None = None
    signal_to_noise: ReportedSignalToNoise | None = None
    so_id: NativeID | None = None
    id: NativeID | None = None
    uncertainty: AlertUncertainty | None = Field(
        default=None, serialization_alias="pos_err"
    )


class EPAlertSourceResult(Record):
    source: AlertSource
    status: Literal[
        "ok", "empty", "partial", "unavailable", "unsupported", "invalid_input"
    ]
    items: tuple[PublishedEPAlert, ...] | None = None
    detail: Text | None = None
    next_cursor: str | None = None


class EPAlertLookupResult(Record):
    sources: tuple[EPAlertSourceResult, ...]
    time_basis: Literal["publication_utc"] = "publication_utc"


class EPAlertUnavailable(Record):
    """No configured source for public WXT Notice search."""

    status: Literal["unavailable"] = "unavailable"
    reason: Literal["notice_capture_not_configured"] = "notice_capture_not_configured"
    alternatives: tuple[str, str] = ("get_ep_alerts", "search_gcn_context")
    items: None = None


class PlanFootprint(Record):
    vertices: Annotated[tuple[EquatorialPosition, ...], Field(min_length=3)]

    @model_validator(mode="after")
    def common_frame(self) -> Self:
        if len({vertex.frame for vertex in self.vertices}) != 1:
            raise ValueError("Footprint vertices must share one coordinate frame.")
        return self


class EPObservationPlan(Record):
    plan_id: Text | None = None
    instrument: Instrument | None = None
    window: TimeWindow | None = None
    time_scale: Text | None = None
    fov: Cone | PlanFootprint | None = None
    status: Text | None = None
    updated_at: Epoch | None = None
    provenance: Provenance | None = None
    synthetic: bool


class EPObservationPlanQuery(Record):
    window: TimeWindow


T = TypeVar("T", EPAlert, EPObservationPlan)


class EPAlertPlanResult(Record, Generic[T]):
    """Records with their data scope. Fixture completeness applies to the sample only."""

    items: tuple[T, ...]
    scope: Literal["synthetic_fixture", "public", "authorized", "unverified"]
    synthetic: bool
    as_of: AwareDatetime | None = None
    result_complete: bool | None = None
    next_cursor: str | None = None


class EPAlertProvider(Protocol):
    async def search_ep_alerts(
        self, query: EPAlertSearch
    ) -> EPAlertPlanResult[EPAlert]: ...

    async def get_ep_alerts(
        self, query: EPAlertByObservation
    ) -> EPAlertPlanResult[EPAlert]: ...


class EPObservationPlanProvider(Protocol):
    async def get_ep_observation_plan(
        self, query: EPObservationPlanQuery
    ) -> EPAlertPlanResult[EPObservationPlan]: ...
