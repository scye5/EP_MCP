"""Provider-independent query geometry, published records and operation outcomes."""

import hashlib
import json
from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import AwareDatetime, Field, JsonValue, computed_field, model_validator

from ep_mcp.models import (
    EnergyBand,
    Epoch,
    Localization,
    Positive,
    Probability,
    Provenance,
    ProviderOutcome,
    Record,
    Text,
)

Frame = Literal["ICRS", "FK5_J2000"]
AngleUnit = Literal["deg", "arcmin", "arcsec"]


class EquatorialPosition(Record):
    ra_deg: Annotated[float, Field(ge=0, lt=360)]
    dec_deg: Annotated[float, Field(ge=-90, le=90)]
    frame: Frame


class Cone(Record):
    center: EquatorialPosition
    radius: Positive
    unit: AngleUnit

    @model_validator(mode="after")
    def spherical_radius(self) -> Self:
        if self.radius > {"deg": 180, "arcmin": 10800, "arcsec": 648000}[self.unit]:
            raise ValueError("cone radius exceeds 180 degrees")
        return self


class TimeWindow(Record):
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end < self.start:
            raise ValueError("end precedes start")
        return self


class ArchiveRecord(Record):
    provenance: Annotated[list[Provenance], Field(min_length=1)]
    original: dict[str, JsonValue] = Field(default_factory=dict)


def archive_request_id(outcome: ProviderOutcome) -> str:
    """Identify a local replay or skipped query from its declared request."""
    key = [outcome.provider, outcome.release, outcome.operation, outcome.query]
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


class Counterpart(ArchiveRecord):
    """A candidate catalogue association."""

    name: Text | None = None
    aliases: tuple[str, ...] = ()
    object_type: Text | None = None
    redshift: float | None = None
    redshift_error: Annotated[float, Field(ge=0)] | None = None
    redshift_frame: Text | None = None
    redshift_flag: Text | None = None
    classifications: dict[str, str] = Field(default_factory=dict)
    references: dict[str, str] = Field(default_factory=dict)
    localization: Localization | None = None
    separation_arcsec: Annotated[float, Field(ge=0, le=648000)] | None = None


class CatalogueSourceCount(ArchiveRecord):
    count: Annotated[int, Field(ge=0)]


class NativeQuantity(Record):
    value: float
    unit: Text
    error_minus: Annotated[float, Field(ge=0)] | None = None
    error_plus: Annotated[float, Field(ge=0)] | None = None


class XRayMeasurement(ArchiveRecord):
    kind: Literal["detection", "upper_limit"]
    quantity: Literal["energy_flux", "photon_flux", "count_rate"]
    measurement: NativeQuantity
    mission: Text | None = None
    instrument: Text | None = None
    detection_likelihood: float | None = None
    signal_to_noise: float | None = None
    observation_id: Text | None = None
    epoch: Epoch | None = None
    end_epoch: Epoch | None = None
    exposure: NativeQuantity | None = None
    position: Localization | None = None
    band: EnergyBand | None = None
    confidence: Probability | None = None
    confidence_convention: Text | None = None
    photon_index: float | None = None
    spectral_model: Text | None = None
    absorption: Text | None = None
    statistic: Text | None = None
    quality_flags: tuple[str, ...] = ()


class ObservationCoverage(ArchiveRecord):
    observation_id: Text
    instrument: Text | None = None
    footprint: Text | None = None
    exposure: NativeQuantity | None = None


class EventRecord(ArchiveRecord):
    name: Text | None = None
    event_type: Text | None = None
    epoch: Epoch | None = None
    localization: Localization | None = None
    qualification: Text | None = None


Item = TypeVar("Item", bound=ArchiveRecord)


class ArchiveQueryResult(Record, Generic[Item]):
    """One archive operation; outcome carries the query, status and coverage."""

    schema_version: Literal["1"] = "1"
    request_id: Text
    outcome: ProviderOutcome
    items: list[Item] = Field(default_factory=list)
    warnings: tuple[str, ...] = ()
    evidence: tuple[Provenance, ...] = ()
    endpoint: Text | None = None
    total_count: Annotated[int, Field(ge=0)] | None = None
    query_limit: Annotated[int, Field(gt=0)] | None = None
    pagination_supported: bool = False
    truncated: bool = False
    next_cursor: Text | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def returned_count(self) -> int:
        return len(self.items)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def query_complete(self) -> bool:
        return (
            self.outcome.status in ("ok", "empty", "nondetection")
            and not self.truncated
            and self.next_cursor is None
        )

    @model_validator(mode="before")
    @classmethod
    def read_snapshot(cls, value: object) -> object:
        # Recompute derived fields when reading a serialized dossier.
        if isinstance(value, dict):
            return {
                k: v
                for k, v in value.items()
                if k not in ("returned_count", "query_complete")
            }
        return value

    @model_validator(mode="after")
    def consistent_items(self) -> Self:
        if (self.truncated or self.next_cursor) and self.outcome.status in (
            "ok",
            "empty",
            "nondetection",
        ):
            raise ValueError("unfinished queries require a partial outcome")
        if self.outcome.status == "nondetection":
            if any(
                not isinstance(item, XRayMeasurement) or item.kind != "upper_limit"
                for item in self.items
            ):
                raise ValueError("nondetection permits only reported upper limits")
        elif self.items and self.outcome.status not in ("ok", "partial"):
            raise ValueError("items require a successful or partial outcome")
        return self


Operation = Literal[
    "resolve_name", "cone_search", "query_history", "search_events", "query_coverage",
    "screening_source_count",
]


class ProviderCapabilities(Record):
    provider: Text
    operations: tuple[Operation, ...]
    release: Text | None = None
    supported_frames: tuple[Frame, ...] = ()
    max_rows: Annotated[int, Field(gt=0)] | None = None
    max_radius_deg: Annotated[float, Field(gt=0, le=180)] | None = None
    limitations: tuple[str, ...] = ()
