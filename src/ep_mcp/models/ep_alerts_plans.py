"""Provisional EP alert and planning interfaces, independent of any wire format."""

from typing import Annotated, Generic, Literal, Protocol, Self, TypeVar

from pydantic import AwareDatetime, Field, model_validator

from ep_mcp.models import Epoch, Probability, Provenance, Record, Text
from ep_mcp.models.archive import Cone, EquatorialPosition, TimeWindow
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


class EPAlert(Record):
    event_id: Text | None = None
    trigger_ids: tuple[Text, ...] = ()
    obs_id: Text | None = None
    revision: NativeID | None = None
    trigger_epoch: Epoch | None = None
    issued_epoch: Epoch | None = None
    position: EquatorialPosition | None = None
    uncertainty: AlertUncertainty | None = None
    significance: AlertSignificance | None = None
    provenance: Provenance | None = None
    synthetic: bool


class EPAlertSearch(Record):
    window: TimeWindow | None = None
    cone: Cone | None = None
    significance: AlertSignificanceThreshold | None = None


class EPAlertByObservation(Record):
    obs_id: Text


class EPAlertUnavailable(Record):
    """The EP Swagger contract currently supplies no alert operation."""

    status: Literal["unsupported"] = "unsupported"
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
