"""Public coverage, protected FXT searches and WXT version navigation."""

from datetime import UTC, timedelta
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, JsonValue, StringConstraints, field_validator, model_validator

from ep_mcp.models import Provenance, Record, Text
from ep_mcp.models.tdic import WXTMeasurement
from ep_mcp.models.archive import EquatorialPosition, TimeWindow
from ep_mcp.models.ep_api import Cursor, ObservationVersions
from ep_mcp.models.ep_coverage import (
    CoverageLookup,
    CoverageStatus,
    Instrument,
    NonnegativeInt,
)

ObservationMode = Literal["fixture", "offline", "live"]
SearchBranch = Literal["position", "source", "public_coverage"]
ObservationStatus = (
    CoverageStatus
    | Literal[
        "missing_selectors",
        "metadata_unsupported",
        "not_found",
        "missing_credential",
        "invalid_credential",
        "access_denied",
        "request_rejected",
    ]
)
ObsID = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,32}$")]
WXTDetector = Annotated[str, StringConstraints(pattern=r"^(?:CMOS)?[0-9]{1,2}$")]


class FXTSearchQuery(Record):
    position: EquatorialPosition | None = None
    source_id: Annotated[int, Field(gt=0, strict=True)] | None = None
    window: TimeWindow | None = Field(
        default=None,
        description="Public EP point coverage, up to 30 days. Requires position.",
    )
    radius_arcsec: Annotated[float, Field(ge=1, le=300, strict=True)] | None = Field(
        default=None,
        description="Cone radius for a position search without a window.",
    )
    limit: Annotated[int, Field(ge=1, le=1000, strict=True)] | None = None
    page_size: Annotated[int, Field(ge=1, le=100, strict=True)] | None = None
    cursor: Cursor | None = None

    @model_validator(mode="after")
    def select_branch(self) -> Self:
        if (self.position is None) == (self.source_id is None):
            raise ValueError("Supply one position or EP source_id.")
        if self.window is not None:
            if self.position is None:
                raise ValueError("Provide position instead of source_id for public time coverage.")
            if self.radius_arcsec is not None:
                raise ValueError(
                    "radius_arcsec cannot be used with window. Public EP coverage checks the "
                    "supplied sky position only. Remove radius_arcsec and keep position, window "
                    "and page_size. For a public cone query of ESA FXT product metadata, use "
                    "backend='astroquery' with position and radius_arcsec and omit window."
                )
            if self.limit is not None:
                raise ValueError("Use page_size instead of limit with a public coverage window.")
            try:
                length = self.window.end.astimezone(UTC) - self.window.start.astimezone(
                    UTC
                )
            except OverflowError as exc:
                raise ValueError(
                    "The time window is outside the supported UTC range."
                ) from exc
            if not timedelta(0) < length <= timedelta(days=30):
                raise ValueError(
                    "The public coverage time range must be positive and at most 30 days."
                )
        elif self.page_size is not None or self.cursor is not None:
            raise ValueError(
                "Page size and cursor apply to public coverage with a time window."
            )
        if self.source_id is not None and self.radius_arcsec is not None:
            raise ValueError("The EP source_id route does not take a radius.")
        return self

    @property
    def branch(self) -> SearchBranch:
        if self.window is not None:
            return "public_coverage"
        return "position" if self.position is not None else "source"


class FXTObservationRecord(Record):
    """Native observation/detector attributes. Pointing coordinates are in degrees."""

    model_config = ConfigDict(extra="ignore")

    obs_id: ObsID
    detnam: Text | None = None
    version: Text | None = None
    record_type: str | None = None
    record_id: int | None = None
    source_id: int | None = None
    spatial_match: str | None = None
    obs_start: str | None = None
    obs_end: str | None = None
    exp_time: Annotated[float, Field(ge=0)] | None = None
    invalid_pointing_pair: list[Literal[-999]] | None = None

    @model_validator(mode="before")
    @classmethod
    def unavailable_pair(cls, data: object) -> object:
        """Preserve the observed invalid pair without treating it as a sky position."""
        if isinstance(data, dict) and data.get("pnt_ra") == data.get("pnt_dec") == -999:
            return dict(data, pnt_ra=None, pnt_dec=None, invalid_pointing_pair=[-999,-999])
        return data

    pnt_ra: Annotated[float, Field(ge=0, le=360)] | None = None
    pnt_dec: Annotated[float, Field(ge=-90, le=90)] | None = None


class FXTReportedFlux(Record):
    """An explicitly supplied field in an identified FXT source observation."""

    native_value: int | float | str
    native_unit: str | None = None
    metadata_status: Literal["unverified"] = "unverified"


class FXTSourceMeasurement(FXTObservationRecord):
    record_id: int
    source_id: int
    flux: FXTReportedFlux | None = None


class FXTDownloadItem(Record):
    model_config = ConfigDict(extra="ignore")

    obs_id: ObsID
    detnam: Text | None = None
    version: Text | None = None
    download_allowed: bool | None = None
    download_public: bool | None = None


class FXTDownloadAuthorization(Record):
    model_config = ConfigDict(extra="ignore")

    authorized_count: NonnegativeInt | None = None
    denied_count: NonnegativeInt | None = None
    authorized_items: list[FXTDownloadItem] = Field(default_factory=list)
    denied_items: list[FXTDownloadItem] = Field(default_factory=list)


class FXTNotebookData(Record):
    """Contract-defined summary plus native rows before classification."""

    model_config = ConfigDict(extra="ignore")

    instrument: Literal["fxt", "FXT"]
    match_type: Literal["position", "source", "source_or_target"]
    source_id: int | None = None
    items: list[dict[str, JsonValue]]
    count: NonnegativeInt
    total: NonnegativeInt
    observation_count: NonnegativeInt
    total_observations: NonnegativeInt
    truncated: bool
    limit: NonnegativeInt | None = None
    download_authorization: FXTDownloadAuthorization | None = None


class FXTNotebookResponse(Record):
    model_config = ConfigDict(extra="ignore")

    status: Literal["success"]
    data: FXTNotebookData


class FXTObservationSelection(Record):
    match_type: Literal["position", "source", "source_or_target"]
    pointings: list[FXTObservationRecord]
    source_measurements: list[FXTSourceMeasurement]
    unclassified_records: list[FXTObservationRecord]
    count: NonnegativeInt
    total: NonnegativeInt
    observation_count: NonnegativeInt
    total_observations: NonnegativeInt
    limit: NonnegativeInt
    truncated: bool
    next_cursor: None = None
    time_scale: Literal["UTC"] = "UTC"
    exposure_unit: Literal["s"] = "s"
    download_authorization: FXTDownloadAuthorization | None = None


class FXTSearchResult(Record):
    query: FXTSearchQuery
    branch: SearchBranch
    source: ObservationMode
    access_scope: Literal["authorized", "public_data"] | None
    synthetic: bool
    status: ObservationStatus
    detail: str | None = None
    upstream_status: int | None = None
    submitted_position: EquatorialPosition | None = None
    submitted_radius_arcsec: float | None = None
    provenance: Provenance | None = None
    observations: FXTObservationSelection | None = None
    coverage: CoverageLookup | None = None


class ObservationDetailQuery(Record):
    so_id: Annotated[int, Field(ge=1, le=2147483647)] | None = None
    obs_id: ObsID | None = None
    instrument: Instrument | None = None
    detnam: WXTDetector | None = None

    @field_validator("so_id", mode="before")
    @classmethod
    def integer_path_selector(cls, value: object) -> object:
        if isinstance(value, str) and 0 < len(value) <= 32 and value.isascii() and value.isdecimal():
            return int(value)
        return value

    @model_validator(mode="after")
    def select_operation(self) -> Self:
        if (self.so_id is None) == (self.obs_id is None):
            raise ValueError("Supply either so_id for WXT detail or obs_id for navigation.")
        if self.so_id is not None and (self.detnam or self.instrument == "FXT"):
            raise ValueError("SO detail takes a WXT SO identifier.")
        return self


class ObservationDetailResult(Record):
    measurement: WXTMeasurement | None = None
    pos_err_unit: Literal["arcmin"] | None = None
    source_observation: dict[str, JsonValue] | None = None
    query: ObservationDetailQuery
    source: ObservationMode
    synthetic: bool
    status: ObservationStatus
    complete_metadata_available: Literal[False] = False
    navigation_access_scope: Literal["release_unverified"] | None = None
    missing_selectors: list[str] = Field(default_factory=list)
    detail: str | None = None
    upstream_status: int | None = None
    navigation: ObservationVersions | None = None
    provenance: Provenance | None = None
