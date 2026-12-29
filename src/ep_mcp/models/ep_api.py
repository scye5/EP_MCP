"""Selectors and response metadata for the pinned TDIC read operations."""

import re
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
ScienceProductType = Literal["IMG", "LC", "BKLC", "PHA", "BKPHA", "ARF", "RMF"]
ProductInstrument = Literal["FXT", "WXT"]
ProductLevel = Annotated[int, Field(ge=1, le=3, strict=True)]
ProductType = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,32}$")]
ProductDetector = Annotated[str, StringConstraints(min_length=1, max_length=10)]
PRODUCT_MANIFEST_SELECTORS = ("instrument", "level", "detnam", "version", "product_type")
ManifestObsID = (
    ObservationID
    | Annotated[str, StringConstraints(pattern=r"^[0-9]{10}$")]
    | Annotated[int, Field(ge=1_000_000_000, le=9_999_999_999, strict=True)]
)
PRODUCT_TYPES_BY_SELECTION: dict[tuple[ProductInstrument, int], frozenset[str]] = {
    ("FXT", 1): frozenset({"EVT"}),
    ("FXT", 2): frozenset({"EXPO", "EXPOPNG", "PDS", "PDSPNG", "IMG", "IMGPNG"}),
    ("FXT", 3): frozenset({
        "GTI", "NOVIGNEXPO", "LC", "LCPNG", "EXPO", "EXPOPNG", "ARF", "RMF",
        "PHA", "PHAPNG", "IMG", "IMGPNG",
    }),
    ("WXT", 3): frozenset({"IMG", "LC", "BKLC", "PHA", "BKPHA", "ARF", "RMF", "CAT"}),
}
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
        "Detailed results are connection-scoped and may expire. For bounded transfer, "
        "start with details.transfer.first_uri in resources/read and follow next_uri. "
        "Base64-decode each data segment and zlib-decompress the concatenated bytes. "
        "Use details.uri for one complete plain JSON response. "
        "Discover compatible formats with resources/templates/list."
    )
    local_metadata_validation: Literal[True] = True
    anonymous_quick_look_validation: Literal[True] = True


class CandidateQuery(TimeWindow):
    """A timezone-qualified open interval up to three days, with an optional cone."""

    cone: Cone | None = None

    @field_validator("start", "end")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("The candidate window is outside the supported UTC range.") from exc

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
            if not re.fullmatch(r"CMOS[0-9]{1,2}", self.detnam):
                raise ValueError("use the exact WXT CMOSnn archive detector name")
        elif self.detnam not in ("FXTA", "FXTB") or self.product_type != "LC":
            raise ValueError(
                "FXT light curves require FXTA or FXTB and product_type LC"
            )
        return self


class LightCurveQuery(ScienceProductQuery):
    product_type: LightCurveType = "LC"


class ProductReferenceQuery(Record):
    """Public product metadata lookup with explicit missing selectors."""

    obs_id: ObservationID = Field(description="11-digit EP observation ID with leading zeros.")
    product_type: ProductType | None = Field(
        default=None,
        description="Short product code such as LC (light curve), IMG (image), or PHA (spectrum).",
    )
    instrument: ProductInstrument | None = Field(
        default=None, description="EP instrument, FXT or WXT.",
    )
    level: ProductLevel | None = Field(
        default=None,
        description=(
            "Archive product level. FXT level 1 includes EVT (event lists). "
            "FXT level 2 includes PDS (power spectra), EXPO (exposure maps), IMG (images), "
            "and their PNG previews. FXT level 3 includes LC (light curves), IMG (images), "
            "PHA (energy spectra), ARF and RMF (response files), GTI (good time intervals), "
            "exposure maps, and selected PNG previews. WXT supports level 3. "
            "Availability depends on the observation, detector, version, and public release."
        ),
    )
    detnam: ProductDetector | None = Field(
        default=None, description="Exact detector name. Use FXTA or FXTB for FXT, or CMOSnn for WXT.",
    )
    version: Version | None = Field(
        default=None,
        description=(
            "Exact selection version for this observation and detector (HLver for FXT). "
            "For example, '01' when confirmed. Preserve leading zeros. "
            "This differs from the returned archive_version."
        ),
    )
    page_size: Annotated[int, Field(ge=1, le=100, strict=True)] = 20
    cursor: Cursor | None = None

    @field_validator("obs_id", mode="before", json_schema_input_type=ManifestObsID)
    @classmethod
    def recover_excel_obs_id(cls, value: object) -> object:
        if isinstance(value, (str, int)) and re.fullmatch(r"[0-9]{10}", str(value)):
            return "0" + str(value)
        return value

    def missing_selectors(self) -> list[str]:
        return [
            key for key in PRODUCT_MANIFEST_SELECTORS
            if getattr(self, key) is None
        ]


class ProductManifestQuery(ProductReferenceQuery):
    instrument: ProductInstrument
    level: ProductLevel
    detnam: ProductDetector
    version: Version
    product_type: ProductType

    @model_validator(mode="after")
    def archive_selector(self) -> Self:
        if self.instrument == "FXT" and self.detnam not in ("FXTA", "FXTB"):
            raise ValueError("Use FXTA or FXTB for FXT.")
        if self.instrument == "WXT" and not re.fullmatch(r"CMOS[0-9]{1,2}", self.detnam):
            raise ValueError("Use the exact WXT CMOSnn detector name.")
        allowed = PRODUCT_TYPES_BY_SELECTION.get((self.instrument, self.level))
        if allowed is None:
            raise ValueError("WXT manifests use level 3.")
        if self.product_type not in allowed:
            raise ValueError(
                f"Choose a supported product_type for {self.instrument} level {self.level}. "
                f"Accepted codes are {', '.join(sorted(allowed))}."
            )
        return self


class TDICRecord(Record):
    """Typed known fields plus verbatim additional metadata from TDIC."""

    model_config = ConfigDict(extra="allow")


class ObservationVersions(TDICRecord):
    latest_version: Text | int
    all_versions: dict[Text, Text]


class ManifestProduct(TDICRecord):
    product_id: Cursor
    obs_id: ObservationID
    instrument: ProductInstrument
    detnam: Text
    version: Version
    level: ProductLevel
    product_type: ProductType
    filename: Text
    mime_type: Text
    content_url: Text
    archive_version: str | None = None
    checksum: str | None = None
    size_bytes: Annotated[int, Field(ge=0)] | None = None


class ScienceProduct(ManifestProduct):
    level: Literal[3]
    product_type: ScienceProductType


class ProductManifestItem(ManifestProduct):
    model_config = ConfigDict(extra="ignore")

    citation_url: None = None
    download_url: str | None = None


class LightCurveProduct(ScienceProduct):
    product_type: LightCurveType


class ProductContinuation(TDICRecord):
    returned_count: Annotated[int, Field(ge=0)]
    has_more: bool
    next_cursor: Cursor | None = None


P = TypeVar("P", bound=ManifestProduct)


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


class PublicProductManifestPage(ProductPage[ProductManifestItem]):
    model_config = ConfigDict(extra="ignore")

    access_scope: Literal["public"]


ManifestSource = Literal["fixture", "offline", "live"]
ManifestStatus = Literal[
    "ok", "missing_selectors", "invalid_selector", "access_denied",
    "not_found_or_inaccessible", "stale_cursor", "selection_too_large",
    "unavailable", "invalid_response", "not_captured",
]


class ProductManifestLookup(Record):
    query: ProductReferenceQuery
    status: ManifestStatus
    source: ManifestSource
    synthetic: bool
    missing_selectors: list[str] = Field(default_factory=list)
    manifest: PublicProductManifestPage | None = None
    provenance: Provenance | None = None
    upstream_status: int | None = None
    truncated: bool = False
    retryable: bool | None = None
    detail: str | None = None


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
