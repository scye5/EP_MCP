"""Selectors and response metadata for the pinned TDIC read operations."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import (
    ConfigDict,
    Field,
    JsonValue,
    StrictFloat,
    StringConstraints,
    field_validator,
    model_validator,
)

from ep_mcp.models import Provenance, Record, Text
from ep_mcp.models.archive import Cone, TimeWindow
from ep_mcp.models.observation import NativeID

ObservationID = Annotated[str, StringConstraints(pattern=r"^[0-9]{11}$")]
Version = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,16}$")]
Cursor = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
LightCurveType = Literal["LC", "BKLC"]
ScienceProductType = Literal["IMG", "LC", "BKLC", "PHA", "BKPHA"]
LiveEPErrorKind = Literal[
    "authentication",
    "expired",
    "revoked",
    "forbidden",
    "rejected",
    "not_found",
    "stale",
    "rate_limit",
    "timeout",
    "network",
    "oversize",
    "http",
    "invalid_response",
]

LiveEPAvailability = Literal[
    "disabled",
    "missing_credential",
    "invalid_credential",
    "available",
    "authentication_failed",
    "expired",
    "revoked",
    "denied",
    "unavailable",
]


class EPCapabilities(Record):
    """Availability for the current MCP connection, with no account information."""

    candidate_mode: Literal["fixture", "offline", "live"]
    live_candidate_metadata: LiveEPAvailability
    local_candidate_snapshot: bool
    result_resource_discovery: str = (
        "Detailed results are connection-scoped and may expire. Use resources/read "
        "with the returned ep://results/ URI. resources/templates/list advertises "
        "the template. resources/list does not enumerate individual results."
    )
    local_metadata_validation: Literal[True] = True
    anonymous_quick_look_validation: Literal[True] = True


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


class ScienceProductQuery(Record):
    """An exact level-3 archive selector for processed images, curves or spectra."""

    instrument: Literal["WXT", "FXT"]
    obs_id: ObservationID
    detnam: Annotated[str, StringConstraints(min_length=1, max_length=10)]
    version: Version
    product_type: ScienceProductType = "LC"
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


class LightCurveQuery(ScienceProductQuery):
    product_type: LightCurveType = "LC"


class TDICRecord(Record):
    """Typed known fields plus verbatim additional metadata from TDIC."""

    model_config = ConfigDict(extra="allow")


class ObservationVersions(TDICRecord):
    latest_version: Text | int
    all_versions: dict[Text, Text]


class ScienceProduct(TDICRecord):
    product_id: Cursor
    obs_id: ObservationID
    instrument: Literal["WXT", "FXT"]
    detnam: Text
    version: Version
    level: Literal[3]
    product_type: ScienceProductType
    filename: Text
    mime_type: Text
    content_url: Text
    archive_version: str | None = None
    checksum: str | None = None
    size_bytes: Annotated[int, Field(ge=0)] | None = None


class LightCurveProduct(ScienceProduct):
    product_type: LightCurveType


class ProductContinuation(TDICRecord):
    returned_count: Annotated[int, Field(ge=0)]
    has_more: bool
    next_cursor: Cursor | None = None


P = TypeVar("P", bound=ScienceProduct)


class ProductPage(TDICRecord, Generic[P]):
    items: list[P]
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


class LightCurvePage(ProductPage[LightCurveProduct]):
    pass


class ScienceProductPage(ProductPage[ScienceProduct]):
    pass


class TARecord(TDICRecord):
    """A native TA review row from an authorized, independently supplied JSON capture."""

    __pydantic_extra__: dict[str, JsonValue] = Field(init=False)
    id: NativeID | None = Field(default=None, description="TA review record ID.")
    src_id: NativeID | None = Field(
        default=None, description="Source ID in this review."
    )
    ta_id: NativeID | None = Field(default=None, description="Reviewer ID.")
    src_type: str | None = None
    category: str | None = None
    classification: str | None = None
    simbad_name: str | None = None
    ref_flux: NativeID | StrictFloat | None = None
    update_date: str | None = None
    comments: str | None = None
    tags: JsonValue = None
    ta: dict[str, JsonValue] | None = None


class TAReviewHistory(Record):
    """Offline review evidence with the IDs and provenance of its SO-scoped capture."""

    candidate_id: NativeID
    so_id: NativeID
    obs_id: str | None = None
    source_id: NativeID | None = None
    detnam: str | None = None
    version: str | None = None
    records: list[TARecord]
    provenance: Provenance
    synthetic: bool
    evidence_role: Literal["supplementary_review"] = "supplementary_review"
    catalogue_independence: Literal["unverified"] = "unverified"


ContentStatus = Literal["metadata_available", "retrieved", "unavailable"]


class SOScienceProduct(Record):
    """A controlled archive file associated at observation, detector and revision level."""

    so_id: Text
    obs_id: ObservationID
    product_type: ScienceProductType
    source_url: Text
    retrieval_status: ContentStatus
    content_type: str | None = None
    file_format: Literal["FITS", "PNG"] | None = None
    metadata: ScienceProduct
    provenance: Provenance
    content_provenance: Provenance | None = None
    failure: LiveEPErrorKind | None = None
    http_status: int | None = None
    retryable: bool | None = None
    synthetic: bool


@dataclass(frozen=True)
class ScienceProductContent:
    """Keep downloaded bytes separate from serializable metadata."""

    record: SOScienceProduct
    data: bytes | None = field(default=None, repr=False)


T = TypeVar("T", bound=Record)


class EPMetadataRead(Record, Generic[T]):
    metadata: T
    provenance: Provenance
