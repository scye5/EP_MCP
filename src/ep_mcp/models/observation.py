"""Lossless export rows and canonical processed detection snapshots."""

from datetime import UTC
from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationInfo,
    field_validator,
    model_validator,
)

from ep_mcp.models import Provenance, Record, Text

T = TypeVar("T")
Status = Literal["confirmed", "inferred", "derived", "unknown"]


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
        description="SourceObservation identifier when supplied separately.",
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


ProductField = Literal[
    "image_url", "lc_url", "light_curve_url", "pdf_url", "spectrum_url"
]


class ProductReference(Record):
    """The native product role and exact upstream reference."""

    field: ProductField
    url: Text


class ProcessedProducts(Record):
    records: str | None = None
    url: str | None = None
    image_url: ProductReference | None = None
    lc_url: ProductReference | None = None
    light_curve_url: ProductReference | None = None
    pdf_url: ProductReference | None = None
    spectrum_url: ProductReference | None = None

    @field_validator(
        "image_url",
        "lc_url",
        "light_curve_url",
        "pdf_url",
        "spectrum_url",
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
    serializer: Literal["native", "NotebookQuickToolSO", "unknown"]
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
