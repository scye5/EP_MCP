"""Findings from the EP quick-look and cross-product reference checks."""

from typing import Literal

from pydantic import AwareDatetime, Field

from ep_mcp.models import Provenance, Record
from ep_mcp.models.observation import NativeID, ObservationProvenance, ProductReference

ValidationField = Literal[
    "image_url", "light_curve_url", "spectrum_url", "ta_records_url"
]
VALIDATION_FIELDS: tuple[ValidationField, ...] = (
    "image_url",
    "light_curve_url",
    "spectrum_url",
    "ta_records_url",
)
Consistency = Literal["consistent", "inconsistent", "insufficient_information"]
Availability = Literal[
    "not_checked",
    "available",
    "inaccessible",
    "not_found_or_inaccessible",
    "redirected",
    "head_unsupported",
    "unexpected_media_type",
    "rate_limited",
    "timeout",
    "unavailable",
]


class ProductScope(Record):
    """Identifiers with separate candidate, association and observation roles."""

    candidate_id: NativeID | None = None
    so_id: NativeID | None = None
    source_id: NativeID | None = None
    obs_id: str | None = None
    detnam: str | None = None
    version: str | None = None
    index_in_det: int | None = None


class AvailabilityCheck(Record):
    status: Availability = "not_checked"
    http_status: int | None = None
    media_type: str | None = None
    checked_at: AwareDatetime | None = None
    synthetic: bool = False


class ProductValidation(Record):
    reference: ProductReference
    source_field: str
    original_url: str | None = None
    reference_origin: Literal["provided", "derived", "missing"]
    url_status: Literal["valid", "invalid", "missing"]
    link_scope: ProductScope | None = None
    declared_scope: ProductScope | None = None
    consistency: Consistency
    findings: list[str] = Field(default_factory=list)
    availability: AvailabilityCheck = Field(default_factory=AvailabilityCheck)


class TAValidation(Record):
    """Schema and linkage findings without the contents of the review records."""

    schema_status: Literal["valid", "invalid", "not_supplied"]
    consistency: Consistency
    record_count: int | None = None
    scope: ProductScope | None = None
    provenance: Provenance | None = None
    findings: list[str] = Field(default_factory=list)


class CrossProductValidation(Record):
    contract_version: Literal["m6.1.3"] = "m6.1.3"
    scope: ProductScope
    products: dict[ValidationField, ProductValidation]
    ta_history: TAValidation
    consistency: Consistency
    findings: list[str] = Field(default_factory=list)
    provenance: ObservationProvenance
