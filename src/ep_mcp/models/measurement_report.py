"""Versioned report combining the EP measurement validation findings."""

from hashlib import sha256
from typing import Literal

from ep_mcp.models import Record, canonical_record_json
from ep_mcp.models.ep_api import EPCapabilities
from ep_mcp.models.metadata_validation import MetadataValidationReport
from ep_mcp.models.product_validation import CrossProductValidation

ValidationStatus = Literal[
    "policy_default", "validated", "inferred", "unresolved", "inaccessible", "skipped", "inconsistent"
]
ValidationOutcome = Literal["partial", "inconsistent"]
CandidateSource = Literal["fixture", "offline", "live", "supplied", "missing"]
ValidationAccess = Literal[
    "local",
    "anonymous_head",
    "tdic_token",
    "authorized_ta_capture",
    "authorized_processed_product",
]


class MeasurementFinding(Record):
    status: ValidationStatus
    evidence_pointer: str | None = None
    requires: ValidationAccess | None = None
    detail: str | None = None


class EPMeasurementValidationReport(Record):
    """Captured metadata, reference checks and capability status for one candidate."""

    contract_version: Literal["m6.1.5"] = "m6.1.5"
    candidate_id: str | None
    candidate_source: CandidateSource
    synthetic: bool | None
    outcome: ValidationOutcome
    capabilities: EPCapabilities
    anonymous_availability_requested: bool
    metadata: MetadataValidationReport | None
    cross_product: CrossProductValidation | None
    findings: dict[str, MeasurementFinding]

    def canonical_json(self) -> str:
        return canonical_record_json(self)

    def sha256(self) -> str:
        return sha256(self.canonical_json().encode("utf-8")).hexdigest()
