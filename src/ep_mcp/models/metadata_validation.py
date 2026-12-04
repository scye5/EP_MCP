"""Serializable findings for EP measurement metadata validation."""

from typing import Literal, Self

from pydantic import JsonValue, model_validator

from ep_mcp.models import Record, Text
from ep_mcp.models.observation import ObservationProvenance

MetadataStatus = Literal[
    "confirmed", "mentor_confirmed", "inferred", "unresolved", "invalid", "derived"
]
InputPresence = Literal["present", "missing", "null", "blank"]


class MetadataCheck(Record):
    """A validation finding with separate slots for observed and inferred values."""

    status: MetadataStatus
    presence: InputPresence
    value: JsonValue = None
    inferred_value: JsonValue = None
    unit: str | None = None
    locator: str | None = None
    evidence: Text
    inputs: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.value is None) != (
            self.status in {"inferred", "unresolved", "invalid"}
        ):
            raise ValueError("only resolved checks carry a value")
        if (self.inferred_value is not None) != (self.status == "inferred"):
            raise ValueError("only inferred checks carry an inferred value")
        return self


class MetadataValidationReport(Record):
    """A report tied to the original row, metadata and source context."""

    contract_version: Literal["m6.1.1"] = "m6.1.1"
    checks: dict[str, MetadataCheck]
    provenance: ObservationProvenance

    @property
    def valid(self) -> bool:
        """Unresolved or missing measurements can occur in a valid record."""
        return all(check.status != "invalid" for check in self.checks.values())
