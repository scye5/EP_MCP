"""Public ESA Einstein Probe archive metadata, in its native ObsCore scope."""

from typing import Annotated, Literal

from pydantic import Field

from ep_mcp.models import Provenance, Record


class EPSAProduct(Record):
    obs_id: Annotated[str, Field(pattern=r"^[0-9]{1,32}$")]
    instrument_name: str | None = None
    target_name: str | None = None
    s_ra: float | None = None
    s_dec: float | None = None
    t_min: float | str | None = None
    t_max: float | str | None = None
    dataproduct_type: str | None = None
    calib_level: int | None = None
    filename: str | None = None
    access_url: str | None = None


class EPSALookup(Record):
    backend: Literal["astroquery"] = "astroquery"
    access_scope: Literal["esa_public_product_metadata"] = "esa_public_product_metadata"
    status: Literal["ok", "empty", "partial", "unavailable", "invalid_input"]
    synthetic: bool = False
    items: list[EPSAProduct] = Field(default_factory=list)
    units: dict[str, str] = Field(default_factory=dict)
    truncated: bool = False
    next_offset: int | None = None
    provenance: Provenance | None = None
    detail: str | None = None
