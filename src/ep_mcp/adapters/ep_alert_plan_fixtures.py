"""Local development fixtures for the three unregistered EP operations."""

from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Literal, Self

from pydantic import AwareDatetime, model_validator

from ep_mcp.models import Record
from ep_mcp.models.ep_alerts_plans import (
    AlertSignificanceThreshold,
    EPAlert,
    EPAlertByObservation,
    EPAlertPlanResult,
    EPAlertSearch,
    EPObservationPlan,
    EPObservationPlanQuery,
)
from ep_mcp.services.coordinates import radius_in, separation_arcsec


class EPAlertPlanFixture(Record):
    synthetic: Literal[True]
    as_of: AwareDatetime
    alerts: tuple[EPAlert, ...]
    plans: tuple[EPObservationPlan, ...]

    @model_validator(mode="after")
    def records_are_synthetic(self) -> Self:
        if not all(row.synthetic for row in self.alerts) or not all(
            row.synthetic for row in self.plans
        ):
            raise ValueError("Every alert or plan in this fixture must be synthetic.")
        return self


def _trigger_utc(alert: EPAlert) -> datetime | None:
    epoch = alert.trigger_epoch
    if epoch is None or epoch.scale != "UTC" or epoch.format != "iso":
        return None
    try:
        value = datetime.fromisoformat(epoch.value)
    except ValueError:
        return None
    return value if value.utcoffset() is not None else None


def _passes_significance(alert: EPAlert, threshold: AlertSignificanceThreshold) -> bool:
    reported = alert.significance
    return (
        reported is not None
        and reported.metric == threshold.metric
        and reported.definition == threshold.definition
        and reported.unit == threshold.unit
        and reported.value >= threshold.minimum
    )


def _matches_alert(alert: EPAlert, query: EPAlertSearch) -> bool:
    if query.window is not None:
        trigger = _trigger_utc(alert)
        if trigger is None or not query.window.start <= trigger < query.window.end:
            return False
    if query.cone is not None and (
        alert.position is None
        or separation_arcsec(query.cone.center, alert.position)
        > radius_in(query.cone, "arcsec")
    ):
        return False
    return query.significance is None or _passes_significance(alert, query.significance)


class SyntheticEPAlertPlanProvider:
    """Read only a labeled fixture. ObsID lookup keeps every matching event and revision."""

    def __init__(self, path: Path | None = None) -> None:
        source = (
            path
            if path is not None
            else files("ep_mcp.adapters").joinpath("data/synthetic_alerts_plans.json")
        )
        with source.open("rb") as stream:
            fixture = stream.read(1_048_577)
        if len(fixture) > 1_048_576:
            raise ValueError("EP alert and plan fixture exceeds the input budget.")
        self._fixture = EPAlertPlanFixture.model_validate_json(fixture, strict=True)

    async def search_ep_alerts(
        self, query: EPAlertSearch
    ) -> EPAlertPlanResult[EPAlert]:
        return EPAlertPlanResult[EPAlert](
            items=tuple(
                row.model_copy(deep=True)
                for row in self._fixture.alerts
                if _matches_alert(row, query)
            ),
            scope="synthetic_fixture",
            synthetic=True,
            as_of=self._fixture.as_of,
            result_complete=True,
        )

    async def get_ep_alerts(
        self, query: EPAlertByObservation
    ) -> EPAlertPlanResult[EPAlert]:
        return EPAlertPlanResult[EPAlert](
            items=tuple(
                row.model_copy(deep=True)
                for row in self._fixture.alerts
                if row.obs_id == query.obs_id
            ),
            scope="synthetic_fixture",
            synthetic=True,
            as_of=self._fixture.as_of,
            result_complete=True,
        )

    async def get_ep_observation_plan(
        self, query: EPObservationPlanQuery
    ) -> EPAlertPlanResult[EPObservationPlan]:
        return EPAlertPlanResult[EPObservationPlan](
            items=tuple(
                row.model_copy(deep=True)
                for row in self._fixture.plans
                if row.window is not None
                and max(row.window.start, query.window.start)
                < min(row.window.end, query.window.end)
            ),
            scope="synthetic_fixture",
            synthetic=True,
            as_of=self._fixture.as_of,
            result_complete=True,
        )
