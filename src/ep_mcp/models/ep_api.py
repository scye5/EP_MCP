"""Selectors and response metadata for the pinned TDIC read operations."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import (
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from ep_mcp.models import Provenance, Record, Text
from ep_mcp.models.archive import Cone, TimeWindow

ObservationID = Annotated[str, StringConstraints(pattern=r"^[0-9]{11}$")]
Version = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,16}$")]
Cursor = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
LightCurveType = Literal["LC", "BKLC"]


class CandidateQuery(TimeWindow):
    """One TDIC open interval with an optional complete spatial selector."""

    cone: Cone | None = None

    @field_validator("start", "end")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def tdic_window(self) -> Self:
        if not timedelta(0) < self.end - self.start <= timedelta(days=3):
            raise ValueError(
                "TDIC candidate windows must be positive and at most three days"
            )
        if self.start.microsecond or self.end.microsecond:
            raise ValueError("use whole-second candidate window boundaries")
        return self


class LightCurveQuery(Record):
    instrument: Literal["WXT", "FXT"]
    obs_id: ObservationID
    detnam: Annotated[str, StringConstraints(min_length=1, max_length=10)]
    version: Version
    product_type: LightCurveType = "LC"
    page_size: Annotated[int, Field(ge=1, le=100, strict=True)] = 20
    cursor: Cursor | None = None

    @model_validator(mode="after")
    def instrument_selector(self) -> Self:
        if self.instrument == "WXT":
            if (
                len(self.detnam) != 6
                or not self.detnam.startswith("CMOS")
                or not self.detnam[-2:].isascii()
                or not self.detnam[-2:].isdecimal()
            ):
                raise ValueError("use the exact WXT CMOSnn archive detector name")
        elif self.detnam not in ("FXTA", "FXTB") or self.product_type != "LC":
            raise ValueError(
                "FXT light curves require FXTA or FXTB and product_type LC"
            )
        return self


class TDICRecord(Record):
    """Typed known fields plus verbatim additional metadata from TDIC."""

    model_config = ConfigDict(extra="allow")


class ObservationVersions(TDICRecord):
    latest_version: Text | int
    all_versions: dict[Text, Text]


class LightCurveProduct(TDICRecord):
    product_id: Cursor
    obs_id: ObservationID
    instrument: Literal["WXT", "FXT"]
    detnam: Text
    version: Version
    level: Literal[3]
    product_type: LightCurveType
    filename: Text
    mime_type: Text
    content_url: Text
    archive_version: str | None = None
    checksum: str | None = None
    size_bytes: Annotated[int, Field(ge=0)] | None = None


class ProductContinuation(TDICRecord):
    returned_count: Annotated[int, Field(ge=0)]
    has_more: bool
    next_cursor: Cursor | None = None


class LightCurvePage(TDICRecord):
    items: list[LightCurveProduct]
    page: ProductContinuation
    result_complete: bool
    access_scope: Literal["public", "authorized"]

    @model_validator(mode="after")
    def coherent_page(self) -> Self:
        if (
            self.page.returned_count != len(self.items)
            or self.page.has_more != bool(self.page.next_cursor)
            or self.page.has_more == self.result_complete
        ):
            raise ValueError("inconsistent TDIC product continuation")
        return self


T = TypeVar("T", bound=Record)


class EPMetadataRead(Record, Generic[T]):
    metadata: T
    provenance: Provenance
