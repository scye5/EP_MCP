"""TDIC processed detection reads. Preserve unmodelled upstream fields."""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, model_validator

from ep_mcp.models import Provenance, Record
from ep_mcp.models.ep_api import Cursor as ProductCursor
from ep_mcp.models.ep_api import ProductManifestQuery
from ep_mcp.models.observation import Dec, RA

ID = Annotated[int, Field(strict=True, ge=1, le=2147483647)]
Cursor = Annotated[int, Field(strict=True, ge=0, le=2147483647)]
Limit = Annotated[int, Field(strict=True, ge=1, le=500)]


class RecentWXT(Record):
    after_so_id: Cursor = 0
    created_after: AwareDatetime | None = None
    limit: Limit = 100


class LatestTA(Record):
    so_ids: list[ID] = Field(min_length=1, max_length=100)


class MeasuredFXT(Record):
    source_id: ID | None = None
    ra: RA | None = None
    dec: Dec | None = None
    radius_arcsec: Annotated[float, Field(gt=0, le=3600)] | None = None
    after_fxt_so_id: Cursor = 0
    limit: Limit = 100

    @model_validator(mode="after")
    def selector(self) -> Self:
        cone = (self.ra, self.dec, self.radius_arcsec)
        if any((v is None) != (self.source_id is not None) for v in cone):
            raise ValueError(
                "Supply source_id alone or ra, dec and radius_arcsec together."
            )
        return self


class Measurement(Record):
    """Retain native quantities. Error confidence and band are unspecified."""

    model_config = ConfigDict(extra="allow", strict=True)
    obs_id: str
    source_id: ID | None = None
    detnam: str | None = None
    ra: RA | None = None
    dec: Dec | None = None
    pos_err: float | None = None
    flux: float | None = None
    flux_err: float | None = None
    net_counts: float | None = None


class WXTMeasurement(Measurement):
    so_id: ID
    obs_start: str
    exp_time: float | None = None
    bkg_counts: float | None = None
    src_significance: float | None = None
    is_variable: bool | None = None
    n_blocks: int | None = None
    max_dsigma: float | None = None
    energy_bands: JsonValue = None
    energy_bands_4sub: JsonValue = None


class FXTMeasurement(Measurement):
    fxt_so_id: ID
    obs_start: str | None = None
    version: str | None = None


class WXTPage(Record):
    data: list[WXTMeasurement]
    count: int
    has_more: bool
    next_after_so_id: Cursor


class FXTPage(Record):
    data: list[FXTMeasurement]
    count: int
    has_more: bool
    next_after_fxt_so_id: Cursor


class Decisions(Record):
    data: list[dict[str, JsonValue]]


class WXTHistory(Record):
    ra: RA
    dec: Dec
    radius_arcsec: Annotated[float, Field(gt=0, le=3600)]
    obs_time_before: AwareDatetime | None = None


class TAHistory(Record):
    so_id: ID


class FirstObservation(Record):
    source_id: ID


class ProcessedProduct(ProductManifestQuery):
    level: Literal[3] = 3
    product_type: Literal["LC", "PHA", "BKLC", "BKPHA", "ARF", "RMF"]
    product_id: ProductCursor | None = None
    offset: Annotated[int, Field(ge=0, strict=True)] = 0
    limit: Annotated[int, Field(ge=1, le=256, strict=True)] = 32


class ResolveTarget(Record):
    name: Annotated[str, Field(min_length=1, max_length=128, pattern=r"^\S(?:[^\r\n]*\S)?$")]


class ProductMetadataQuery(Record):
    product_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9._~-]{1,2048}$")]

    @model_validator(mode="after")
    def opaque_id(self) -> Self:
        if self.product_id in {".", ".."}:
            raise ValueError("Supply a controlled product ID from a TDIC manifest.")
        return self


class ResolvedTarget(Record):
    name: str
    source_id: ID | None
    ra_deg: RA
    dec_deg: Dec
    coordinate_frame: None = None
    resolver_type: str | None
    kind: Literal["tdic_source", "proposal_target", "coordinates"]


class NoMatchHistory(Record):
    start_time: AwareDatetime
    end_time: AwareDatetime

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if not 0 < (self.end_time - self.start_time).total_seconds() <= 86400:
            raise ValueError("Select a positive window up to 24 hours.")
        return self


class WXTObservations(Record):
    source_id: ID | None = None
    ra: RA | None = None
    dec: Dec | None = None
    radius_arcsec: Annotated[float, Field(ge=1, le=300)] | None = None
    limit: Limit = 100

    @model_validator(mode="after")
    def selector(self) -> Self:
        cone = (self.ra, self.dec, self.radius_arcsec)
        if any((v is None) != (self.source_id is not None) for v in cone):
            raise ValueError("Supply source_id alone or a complete cone.")
        return self


ProcessedQuery = (
    NoMatchHistory
    | FirstObservation
    | RecentWXT
    | LatestTA
    | WXTHistory
    | TAHistory
    | WXTObservations
    | MeasuredFXT
    | ProcessedProduct
    | ResolveTarget
    | ProductMetadataQuery
)


class TDICRead(Record):
    query: ProcessedQuery
    content_provenance: Provenance | None = None
    native: dict[str, JsonValue]
    provenance: Provenance
    synthetic: bool
    pos_err_unit: Literal["arcmin"] | None = None


class FluxAudit(Record):
    """Per-row metadata only. Energy sub-bands and file errors are separate evidence."""

    branch: str
    separation_arcsec: float | None = None
    within_search_radius: bool | None = None
    index: int
    evidence_id: str
    obs_id: str
    so_id: ID | None = None
    fxt_so_id: ID | None = None
    source_id: ID | None = None
    flux: float | None = None
    flux_err: float | None = None
    flux_band: JsonValue = None
    error_definition: JsonValue = None
    error_confidence: JsonValue = None
    absorption: JsonValue = None


class ResponseModeAudit(Record):
    pha_keywords: dict[str, str] = Field(default_factory=dict)
    response_keywords: dict[str, str] = Field(default_factory=dict)
    pha_modes: list[str] = Field(default_factory=list)
    response_modes: list[str] = Field(default_factory=list)
    status: Literal["match", "mismatch", "ambiguous", "unknown"] = "unknown"


class ResponseCalibrationCheck(Record):
    pha_values: list[str] = Field(default_factory=list)
    response_values: list[str] = Field(default_factory=list)
    status: Literal["match", "mismatch", "ambiguous", "unknown"] = "unknown"


class ResponseValidityAudit(Record):
    observation_date: str | None = None
    declared_start: str | None = None
    declared_end: str | None = None
    status: Literal["outside", "within_calendar_bounds", "unknown"] = "unknown"


class ResponseLinkAudit(Record):
    calibration: dict[str, ResponseCalibrationCheck] = Field(default_factory=dict)
    caldb_filter_codes: list[str] = Field(default_factory=list)
    validity: ResponseValidityAudit = Field(default_factory=ResponseValidityAudit)
    mode: ResponseModeAudit = Field(default_factory=ResponseModeAudit)
    fit_compatibility: Literal["unverified", "mode_conflict"] = "unverified"
    pha_keyword: Literal["ANCRFILE", "RESPFILE"]
    pha_reference: str | None = None
    archive_filename: str | None = None
    selector_matches: bool | None = None
    status: Literal["explicit_reference", "missing_reference", "different_reference",
                    "conflicting_selector", "unverified_product"] = "unverified_product"


class FXTSpectralAudit(Record):
    files: dict[str, str] = Field(default_factory=dict)
    arf: ResponseLinkAudit
    rmf: ResponseLinkAudit
    source_extraction: Literal["unverified"] = "unverified"


class TDICSummary(Record):
    rows: dict[str, int] = Field(default_factory=dict)
    gaps: dict[str, str] = Field(default_factory=dict)
    numerical_tables: list[str] = Field(default_factory=list)
    response_summaries: list[str] = Field(default_factory=list)
    target_source_id_match: bool | None = None
    outside_search_radius: int = 0
    audited_rows: int = 0
    missing_bands: int = 0
    missing_error_definitions: int = 0
    distinct_prior_observations: int = 0
    association_scope: Literal["cone_or_catalogue_link_only"] = (
        "cone_or_catalogue_link_only"
    )


class FXTProductTarget(Record):
    product_id: str | None = None
    obs_id: str | None = None
    detector: str | None = None
    version: str | None = None
    content_evidence_id: str | None = None
    object_name: str | None = None
    position: list[float] | None = None
    fits_frame: str | None = None
    fits_equinox: float | None = None
    catalogue_offsets_arcsec: dict[str, float] = Field(default_factory=dict)
    catalogue_evidence_ids: dict[str, list[str]] = Field(default_factory=dict)
    extraction_id: str | None = None
    fit_id: str | None = None
    scope: Literal["fits_target_position_only"] = "fits_target_position_only"


class TDICEvidence(Record):
    fxt_spectral_audit: FXTSpectralAudit | None = None
    fxt_product_targets: dict[str, FXTProductTarget] = Field(default_factory=dict)
    policy: Literal["tdic-context-v1"] = "tdic-context-v1"
    summary: TDICSummary = Field(default_factory=TDICSummary)
    reads: dict[str, TDICRead] = Field(default_factory=dict)
    flux_rows: list[FluxAudit] = Field(default_factory=list)
    pointing_provenance: Provenance | None = None
    pointing: dict[str, JsonValue] | None = None
    detail_provenance: Provenance | None = None
    wxt_detail: dict[str, JsonValue] | None = None
