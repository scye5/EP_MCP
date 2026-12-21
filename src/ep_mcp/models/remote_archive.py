"""Bounded public archive lookups, separate from formal assessment inputs."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, model_validator

from ep_mcp.models import Record
from ep_mcp.models.archive import EquatorialPosition, TimeWindow


class ArchiveLookup(Record):
    dataset: Literal["rosat_2rxs", "hiligt", "alerts", "allwise"]
    position: EquatorialPosition
    radius_arcsec: Annotated[float, Field(gt=0, le=3600)] | None = None
    window: TimeWindow | None = None
    alert_from: Literal["gcn_circular", "atel"] | None = None

    @model_validator(mode="after")
    def scope(self) -> Self:
        if (self.dataset == "alerts") != (self.window is not None):
            raise ValueError("Supply a time window only for alerts")
        if self.alert_from is not None and self.dataset != "alerts":
            raise ValueError("Alert source selection applies only to alerts")
        if (self.dataset == "hiligt") != (self.radius_arcsec is None):
            raise ValueError("Supply a radius for every dataset except HiLIGT")
        return self


class ArchiveEvidence(Record):
    lookup: ArchiveLookup
    route: Literal["nadc", "native", "irsa"]
    endpoint: str
    operation: str
    retrieved_at: datetime
    response_sha256: str | None = None
    records: list[dict[str, JsonValue]]
    warnings: list[str]
    status: Literal["ok", "empty", "partial", "unavailable"]
