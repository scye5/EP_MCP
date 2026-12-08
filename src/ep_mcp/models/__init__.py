"""Internal M0 records. No field name implies an upstream EP mapping."""

import json
import math
from datetime import UTC
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

Text = Annotated[str, Field(min_length=1)]
Positive = Annotated[float, Field(gt=0)]
Probability = Annotated[float, Field(gt=0, le=1)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Record(BaseModel):
    """Reject unknown fields and nonfinite scientific quantities."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# 指纹必须跨机器一致：同一份数据在两台电脑上算出的哈希应当相同。但 libm、
# BLAS 在不同芯片上算出的最后一位本就不同（相对差约 1e-16），而哈希只要差一个
# 字符就面目全非。因此序列化前把浮点统一截到 12 位有效数字——比任何 EP 物理量
# 都精细得多，同时把机器噪声抹平。
SIGNIFICANT_DIGITS = 12


def quantize_floats(value: JsonValue) -> JsonValue:
    """Round every float to a fixed number of significant digits."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return value
        rounded = float(f"{value:.{SIGNIFICANT_DIGITS}g}")
        return 0.0 if rounded == 0 else rounded
    if isinstance(value, dict):
        return {key: quantize_floats(item) for key, item in value.items()}
    if isinstance(value, list):
        return [quantize_floats(item) for item in value]
    return value


def canonical_record_json(record: Record) -> str:
    """Serialize a captured record deterministically for hashing and replay."""
    return json.dumps(
        quantize_floats(record.model_dump(mode="json")),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


class Epoch(Record):
    """Keep the original lexical precision and reported time system."""

    value: Text
    format: Text
    scale: Text | None = None


class Localization(Record):
    """Normalized ICRS position with original uncertainty representation."""

    ra_deg: Annotated[float, Field(ge=0, lt=360)]
    dec_deg: Annotated[float, Field(ge=-90, le=90)]
    reference_epoch: Epoch | None = None
    radius_arcsec: Positive | None = None
    confidence: Probability | None = None
    error_components: Text | None = None
    original: dict[str, JsonValue]


class EnergyBand(Record):
    low_kev: Positive
    high_kev: Positive

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.high_kev <= self.low_kev:
            raise ValueError("energy bounds must increase")
        return self


class FluxMeasurement(Record):
    """Native processed measurement or bound. Missing flux has no record."""

    kind: Literal["measurement", "upper_limit"]
    value: float
    unit: Text
    band: EnergyBand | None = None
    error_minus: Annotated[float, Field(ge=0)] | None = None
    error_plus: Annotated[float, Field(ge=0)] | None = None
    confidence: Probability | None = None
    statistic: Literal["peak", "mean", "integrated", "unknown"] = "unknown"
    absorption: Literal["absorbed", "unabsorbed", "unknown"] = "unknown"
    spectral_model: Text | None = None
    epoch: Epoch | None = None
    original: dict[str, JsonValue]


class Provenance(Record):
    """Identify the source record and the extraction used for this snapshot."""

    evidence_id: Text
    provider: Text
    record_id: Text
    source_url: Text | None = None
    retrieved_at: AwareDatetime
    revision: Text | None = None
    release: Text | None = None
    field_locator: Text
    extraction_method: Text
    request_sha256: Digest | None = None
    response_sha256: Digest | None = None

    @field_validator("retrieved_at")
    @classmethod
    def normalize_utc(cls, value: AwareDatetime) -> AwareDatetime:
        return value.astimezone(UTC)


class Candidate(Record):
    """Internal processed candidate snapshot with nullable published metadata."""

    schema_version: Literal["0.1"] = "0.1"
    candidate_id: Text
    provider: Text
    provider_id: Text
    revision: Text | None = None
    instrument: Text | None = None
    published_status: Text | None = None
    localization: Localization | None = None
    event_epoch: Epoch | None = None
    duration_seconds: Annotated[float, Field(ge=0)] | None = None
    fluxes: list[FluxMeasurement] = Field(default_factory=list)
    provenance: Annotated[list[Provenance], Field(min_length=1)]


class ProviderOutcome(Record):
    """Operation-level result independent of a measurement's value."""

    schema_version: Literal["0.1"] = "0.1"
    provider: Text
    operation: Text
    query: dict[str, JsonValue]
    release: Text | None = None
    status: Literal[
        "ok",
        "partial",
        "empty",
        "nondetection",
        "unavailable",
        "unsupported",
        "invalid_input",
        "not_queried",
    ]
    coverage: Literal["covered", "no_coverage", "outside_release", "unknown"] = (
        "unknown"
    )
    retryable: bool | None = None
    detail: Text | None = None
