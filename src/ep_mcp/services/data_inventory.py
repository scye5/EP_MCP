"""Bounded inventory of metadata selections. No product content is read."""

from collections.abc import Iterable
from html import escape
from typing import Self

from pydantic import Field, computed_field, model_validator

from ep_mcp.models import Record, Text
from ep_mcp.models.ep_api import (
    PRODUCT_TYPES_BY_SELECTION,
    ObservationID,
    ProductManifestLookup,
    ProductReferenceQuery,
)
from ep_mcp.models.observation import Observation
from ep_mcp.services.product_manifest import ProductManifestService


class InventoryQuery(Record):
    target_name: Text | None = Field(default=None, max_length=128)
    obs_id: ObservationID | None = None
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def one_identifier(self) -> Self:
        if (self.target_name is None) == (self.obs_id is None):
            raise ValueError("Supply exactly one target_name or obs_id.")
        return self


class InventoryRow(Record):
    product_type: str
    level: int
    filename: str
    size_bytes: int | None


class InventoryTable(Record):
    """Files reported for one observation, instrument, detector and selection version."""

    obs_id: str
    instrument: str
    detnam: str
    version: str
    rows: list[InventoryRow]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def markdown(self) -> str:
        lines = ["| 类型 | Level | 文件 | 大小 |", "|---|---|---|---:|"]
        for row in self.rows:
            size = "未提供" if row.size_bytes is None else f"{row.size_bytes:,} B"
            filename = escape(row.filename)
            for char in r"|`*_[]~":
                filename = filename.replace(char, "\\" + char)
            lines.append(f"| {row.product_type} | L{row.level} | {filename} | {size} |")
        return "\n".join(lines)


def product_tables(selections: list[ProductManifestLookup]) -> list[InventoryTable]:
    groups: dict[tuple[str, str, str, str], InventoryTable] = {}
    for selection in selections:
        if selection.manifest is None:
            continue
        for item in selection.manifest.items:
            key = (item.obs_id, item.instrument, item.detnam, item.version)
            if key not in groups:
                groups[key] = InventoryTable(obs_id=item.obs_id, instrument=item.instrument,
                                             detnam=item.detnam, version=item.version, rows=[])
            groups[key].rows.append(InventoryRow(product_type=item.product_type, level=item.level,
                                                 filename=item.filename, size_bytes=item.size_bytes))
    return list(groups.values())


class InventoryResult(Record):
    tables: list[InventoryTable]
    obs_ids: list[str]
    selections: list[ProductManifestLookup]
    next_offset: int | None
    scope: str


# Maintainer-supplied observation associations, not evidence of file availability.
_REPORTED = {"06800000197": "05", "01709114858": "04"}


async def inventory(
    args: InventoryQuery, service: ProductManifestService, observations: Iterable[Observation]
) -> InventoryResult:
    ids = {args.obs_id} if args.obs_id else set()
    name = (args.target_name or "").strip().casefold()
    if name == "ep241101a":
        ids.update(_REPORTED)
    wxt = set()
    for obs in observations:
        identity = obs.identity
        oid = identity.obs_id
        if not oid or len(oid) != 11 or not oid.isascii() or not oid.isdecimal():
            continue
        aliases = (identity.src_name, identity.ep_name, identity.wxt_name)
        if name and any(v and v.strip().casefold() == name for v in aliases):
            ids.add(oid)
        if (obs.pipeline.detnam or "").startswith("CMOS") and obs.pipeline.version:
            wxt.add((oid, str(obs.pipeline.detnam), obs.pipeline.version))
    provider = service.provider
    queries: list[ProductReferenceQuery] = []
    if provider.source != "live" and hasattr(provider, "captured_queries"):
        queries.extend(q for q in provider.captured_queries() if q.obs_id in ids)
        scope = "Captured manifest pages only."
    else:
        for oid in sorted(ids):
            versions = [_REPORTED[oid]] if oid in _REPORTED else ["01", "02", "03", "04", "05"]
            for (instrument, level), types in PRODUCT_TYPES_BY_SELECTION.items():
                pairs = (
                    [(d, version) for version in versions for d in ("FXTA", "FXTB")]
                    if instrument == "FXT" else
                    sorted((d, v) for o, d, v in wxt if o == oid)
                )
                for detector, version in pairs:
                    for code in sorted(types):
                        queries.append(ProductReferenceQuery(
                            obs_id=oid, instrument=instrument, level=level, detnam=detector,
                            version=version, product_type=code,
                        ))
        scope = ("FXT uses the reported version for the two EP241101a observations and "
                 "probes 01 through 05 elsewhere. WXT requires snapshot detector/version metadata. "
                 "Other versions and observations may exist.")
    end = args.offset + 8
    rows = []
    for q in queries[args.offset:end]:
        rows.append(await service.lookup(q))
        if rows[-1].upstream_status in (401, 403, 429):
            break
    following = args.offset + len(rows)
    return InventoryResult(tables=product_tables(rows), obs_ids=sorted(ids), selections=rows, scope=scope,
                           next_offset=following if following < len(queries) else None)


