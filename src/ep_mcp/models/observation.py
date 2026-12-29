"""Lossless export rows and canonical processed detection snapshots."""

from datetime import UTC
from typing import Annotated, Generic, Literal, Self, TypeVar
from urllib.parse import urlsplit

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    StrictStr,
    ValidationInfo,
    field_validator,
    model_validator,
)

from ep_mcp.models import Provenance, Record, Text

T = TypeVar("T")
Status = Literal["policy_default", "confirmed", "inferred", "derived", "unknown"]


class SourceObservation(BaseModel):
    """Use model_dump(exclude_unset=True) to retain explicit nulls and native types."""

    model_config = ConfigDict(extra="allow")
    id: JsonValue = None
    so_id: JsonValue = None
    source_id: JsonValue = None
    src_name: JsonValue = None
    obs_id: JsonValue = None
    detnam: JsonValue = None
    index_in_det: JsonValue = None
    ep_name: JsonValue = None
    wxt_name: JsonValue = None
    ra: JsonValue = None
    dec: JsonValue = None
    pos_err: JsonValue = None
    r_ra: JsonValue = None
    r_dec: JsonValue = None
    r_sep: JsonValue = None
    obs_time: JsonValue = None
    flux: JsonValue = None
    frac_flux: JsonValue = None
    known_flux: JsonValue = None
    ratio_flux: JsonValue = None
    in_outburst: JsonValue = None
    first_wxt_detection: JsonValue = None
    type: JsonValue = None
    classification: JsonValue = None
    category: JsonValue = None
    ai_classification: JsonValue = None
    tags: JsonValue = None
    trigger: JsonValue = None
    significance: JsonValue = None
    exp_time: JsonValue = None
    ai_prob: JsonValue = None
    simbad_name: JsonValue = None
    simbad_edited: JsonValue = None
    records: JsonValue = None
    url: JsonValue = None
    image_url: JsonValue = None
    lc_url: JsonValue = None
    light_curve_url: JsonValue = None
    pdf_url: JsonValue = None
    spectrum_url: JsonValue = None
    version: JsonValue = None
    comments: JsonValue = None
    ta_name: JsonValue = None
    agent_analysis: JsonValue = None
    ai_quicklook_alert: JsonValue = None
    ai_params: JsonValue = None
    instrument: JsonValue = None


class ScientificParameter(Record, Generic[T]):
    """A value and the evidence supporting its interpretation."""

    value: T | None
    status: Status
    evidence: Text
    inputs: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.value is None) != (self.status == "unknown"):
            raise ValueError(
                "unknown status requires null and resolved status requires a value"
            )
        return self


class Identity(Record):
    id: str | None = Field(
        default=None, description="Stable candidate-source identifier from EP id."
    )
    so_id: str | None = Field(
        default=None,
        description="SourceObservation identifier from an explicit field, documented serializer, or corroborated TDIC link.",
    )
    source_id: str | None = None
    obs_id: str | None = None
    src_name: str | None = None
    ep_name: str | None = None
    wxt_name: str | None = None
    index_in_det: int | None = None


RA = Annotated[float, Field(ge=0, lt=360)]
Dec = Annotated[float, Field(ge=-90, le=90)]
Nonnegative = Annotated[float, Field(ge=0)]


class DetectionLocalization(Record):
    """Equatorial position, reported positional error and adopted analysis radius."""

    ra: RA | None = None
    dec: Dec | None = None
    r_ra: RA | None = None
    r_dec: Dec | None = None
    r_sep: Nonnegative | None = None
    pos_err: Nonnegative | None = None
    reported_radius_arcsec: ScientificParameter[Nonnegative] | None = None
    radius_arcsec: ScientificParameter[Nonnegative] | None = None


class Timing(Record):
    obs_time: AwareDatetime | None = None
    exp_time: Nonnegative | None = None

    @field_validator("obs_time")
    @classmethod
    def utc(cls, v: AwareDatetime | None) -> AwareDatetime | None:
        return v.astimezone(UTC) if v else None


class Photometry(Record):
    flux: float | None = None
    known_flux: float | None = None


class Activity(Record):
    ratio_flux: float | None = None
    frac_flux: Annotated[float, Field(ge=0, le=100)] | None = None
    in_outburst: bool | None = None
    first_wxt_detection: bool | None = None


class Classification(Record):
    type: str | None = None
    classification: str | None = None
    category: str | None = None
    ai_classification: str | None = None
    ai_prob: float | None = None
    simbad_name: str | None = None
    simbad_edited: bool | None = None
    tags: JsonValue = None


class DetectionQuality(Record):
    significance: float | None = None


NativeID = StrictInt | StrictStr
ProductField = Literal[
    "image_url",
    "lc_url",
    "light_curve_url",
    "pdf_url",
    "spectrum_url",
    "url",
    "records",
    "ta_records_url",
]
ProductType = Literal[
    "image_preview",
    "light_curve_reference",
    "light_curve_quicklook",
    "detection_report",
    "spectrum_quicklook",
    "so_page",
    "review_history",
    "ta_record_json",
]
PRODUCT_TYPES: dict[str, ProductType] = {
    "image_url": "image_preview",
    "lc_url": "light_curve_reference",
    "light_curve_url": "light_curve_quicklook",
    "pdf_url": "detection_report",
    "spectrum_url": "spectrum_quicklook",
    "url": "so_page",
    "records": "review_history",
    "ta_records_url": "ta_record_json",
}


class ProductReference(Record):
    """An EP link and its scope. Upstream access is unverified by the server."""

    field: ProductField
    url: Text | None
    product_type: ProductType
    access_status: Literal["unverified", "missing"]
    candidate_id: NativeID | None = None
    so_id: NativeID | None = None
    source_id: NativeID | None = None
    obs_id: str | None = None
    detnam: str | None = None
    version: str | None = None
    provenance: Provenance | None = None
    synthetic: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def legacy_reference(cls, data: object) -> object:
        if isinstance(data, dict):
            field = data.get("field")
            if isinstance(field, str) and field in PRODUCT_TYPES:
                return {
                    "product_type": PRODUCT_TYPES[field],
                    "access_status": "unverified" if data.get("url") else "missing",
                    **data,
                }
        return data

    @field_validator("url")
    @classmethod
    def web_link(cls, value: str | None) -> str | None:
        if value is not None:
            parsed = urlsplit(value)
            if (
                any(char.isspace() or ord(char) < 32 for char in value)
                or "\\" in value
                or parsed.username is not None
                or parsed.password is not None
                or not (
                    parsed.scheme in ("http", "https")
                    and parsed.hostname
                    or value.startswith("/")
                    and not value.startswith("//")
                )
            ):
                raise ValueError("expected an HTTP(S) URL or a root-relative path")
        return value

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.product_type != PRODUCT_TYPES[self.field]:
            raise ValueError("product type conflicts with the reference field")
        if (self.url is None) != (self.access_status == "missing"):
            raise ValueError("missing product references require a null URL")
        return self


class ProcessedProducts(Record):
    records: str | None = None
    url: str | None = None
    image_url: ProductReference | None = None
    lc_url: ProductReference | None = None
    light_curve_url: ProductReference | None = None
    pdf_url: ProductReference | None = None
    spectrum_url: ProductReference | None = None
    ta_records_url: ProductReference | None = None

    @field_validator("records", "url")
    @classmethod
    def page_link(cls, value: str | None) -> str | None:
        return ProductReference.web_link(value)

    @field_validator(
        "image_url",
        "lc_url",
        "light_curve_url",
        "pdf_url",
        "spectrum_url",
        "ta_records_url",
        mode="before",
    )
    @classmethod
    def product_reference(cls, value: object, info: ValidationInfo) -> object:
        if isinstance(value, str):
            return {"field": info.field_name, "url": value}
        return value

    @model_validator(mode="after")
    def consistent_roles(self) -> Self:
        for field in (
            "image_url",
            "lc_url",
            "light_curve_url",
            "pdf_url",
            "spectrum_url",
            "ta_records_url",
        ):
            ref = getattr(self, field)
            if ref is not None and ref.field != field:
                raise ValueError("product reference conflicts with its field")
        return self


class PipelineMetadata(Record):
    version: str | None = None
    detnam: str | None = None
    instrument: str | None = None
    trigger: str | None = None
    comments: str | None = None
    ta_name: str | None = None
    agent_analysis: JsonValue = None
    ai_quicklook_alert: JsonValue = None
    ai_params: JsonValue = None


class SourceContext(Record):
    origin: Text
    release: Text
    serializer: Literal["native", "NotebookQuickToolSO", "TDICSourceObservation", "unknown"]
    retrieved_at: AwareDatetime
    synthetic: bool
    instrument: Text | None = None

    @field_validator("retrieved_at")
    @classmethod
    def utc(cls, value: AwareDatetime) -> AwareDatetime:
        return value.astimezone(UTC)


class TableLocation(Record):
    filename: Text
    file_sha256: Text
    sheet: str | None
    row: Annotated[int, Field(ge=2)]


class ObservationProvenance(Record):
    table: TableLocation | None = None
    api: Provenance | None = None
    context: SourceContext
    evidence_id: Text
    policy_version: Text
    payload: dict[str, JsonValue]
    measurement_metadata: dict[str, JsonValue]
    # Each locator indexes payload within this evidence record.
    locators: dict[str, str]
    quarantined: bool = False
    issues: dict[str, str]


class Observation(Record):
    identity: Identity
    localization: DetectionLocalization
    timing: Timing
    photometry: Photometry
    activity: Activity
    classification: Classification
    quality: DetectionQuality
    products: ProcessedProducts
    pipeline: PipelineMetadata
    metadata: dict[str, ScientificParameter[JsonValue]]
    provenance: ObservationProvenance
