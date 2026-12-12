"""Typed public archive coverage queries and their scientific scope."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, JsonValue, field_validator, model_validator

from ep_mcp.models import Provenance, Record, Text
from ep_mcp.models.ep_api import Cursor, ObservationID

CoverageMode = Literal["fixture", "offline", "live"]
CoverageStatus = Literal[
    "ok",
    "not_captured",
    "access_denied",
    "invalid_request",
    "stale_cursor",
    "query_too_broad",
    "unavailable",
    "invalid_response",
]
Instrument = Literal["FXT", "WXT"]
NonnegativeInt = Annotated[int, Field(ge=0)]
RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt](?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:\.[0-9]{1,6})?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


class CoverageQuery(Record):
    """A point in ICRS and a half-open UTC query window of up to 30 days."""

    instrument: Instrument
    frame: Literal["ICRS"] = "ICRS"
    mode: Literal["observed"] = "observed"
    ra_deg: Annotated[float, Field(ge=0, lt=360, strict=True)]
    dec_deg: Annotated[float, Field(ge=-90, le=90, strict=True)]
    start_time: AwareDatetime
    end_time: AwareDatetime
    page_size: Annotated[int, Field(ge=1, le=100, strict=True)] = 20
    cursor: Cursor | None = None

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def qualified_timestamp(cls, value: object) -> object:
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str) or not RFC3339.fullmatch(value):
            raise ValueError(
                "Use a timezone-qualified RFC3339 timestamp with up to six fractional digits."
            )
        return datetime.fromisoformat(value.upper())

    @model_validator(mode="after")
    def normalize_window(self) -> Self:
        try:
            self.start_time = self.start_time.astimezone(UTC)
            self.end_time = self.end_time.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError(
                "The timestamp is outside the supported UTC range."
            ) from exc
        if not timedelta(0) < self.end_time - self.start_time <= timedelta(days=30):
            raise ValueError("The end must follow the start by at most 30 days.")
        return self

    def upstream_body(self) -> dict[str, JsonValue]:
        return self.model_dump(mode="json", exclude={"frame"}, exclude_none=True)


class CoverageWindow(Record):
    obs_id: ObservationID
    detnam: Text
    version: str | None = None
    start_time: AwareDatetime
    end_time: AwareDatetime

    @field_validator("start_time", "end_time")
    @classmethod
    def normalize_utc(cls, value: AwareDatetime) -> AwareDatetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError(
                "The observation window is outside the supported UTC range."
            ) from exc


class CoveragePagination(Record):
    returned_count: NonnegativeInt
    has_more: bool
    next_cursor: Cursor | None = None


class CoveragePage(Record):
    """One page plus EP's query-wide coverage summary."""

    instrument: Instrument
    mode: Literal["observed"]
    assessment_scope: Literal["public_data"]
    coverage_status: Literal["covered", "unknown"]
    result_complete: bool
    missing_geometry_count: NonnegativeInt
    matched_observations: NonnegativeInt | None = None
    covered_wall_time_s: Annotated[float, Field(ge=0)] | None = None
    effective_exposure_s: None = None
    items: Annotated[list[CoverageWindow], Field(max_length=100)]
    page: CoveragePagination
    warnings: list[str]

    @model_validator(mode="after")
    def coherent_summary(self) -> Self:
        if (
            self.page.returned_count != len(self.items)
            or self.page.has_more != (self.page.next_cursor is not None)
            or (self.page.has_more and not self.items)
        ):
            raise ValueError("Inconsistent EP coverage pagination.")
        if self.missing_geometry_count and (
            self.result_complete
            or self.matched_observations is not None
            or self.covered_wall_time_s is not None
        ):
            raise ValueError("Missing geometry conflicts with the EP coverage summary.")
        if self.coverage_status == "unknown" and (
            self.items or self.matched_observations or self.covered_wall_time_s
        ):
            raise ValueError(
                "Unknown EP coverage conflicts with matching observations."
            )
        return self

    def validate_for(self, query: CoverageQuery) -> None:
        if (
            self.instrument != query.instrument
            or len(self.items) > query.page_size
            or (query.cursor is not None and query.cursor == self.page.next_cursor)
            or any(
                not query.start_time <= row.start_time < row.end_time <= query.end_time
                for row in self.items
            )
            or (
                self.covered_wall_time_s is not None
                and self.covered_wall_time_s
                > (query.end_time - query.start_time).total_seconds()
            )
        ):
            raise ValueError("EP coverage response does not match the requested page.")


class CoverageLookup(Record):
    """One attempt, including scope and provenance when archive data are unavailable."""

    query: CoverageQuery
    source: CoverageMode
    synthetic: bool
    status: CoverageStatus
    coverage: CoveragePage | None = None
    truncated: bool = False
    upstream_status: int | None = None
    retryable: bool | None = None
    detail: str | None = None
    provenance: Provenance | None = None
