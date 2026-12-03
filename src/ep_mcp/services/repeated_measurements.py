"""Collapse repeated native measurements while retaining their evidence."""

import json
from collections.abc import Iterable
from typing import TypeVar

from ep_mcp.models.archive import ArchiveRecord

T = TypeVar("T", bound=ArchiveRecord)


def deduplicate_measurements(
    records: Iterable[T], *, field_scoped: bool = False
) -> list[T]:
    """Merge equal payloads for the same native record, retaining each provenance."""
    unique: dict[tuple[str | None, ...], T] = {}
    for record in records:
        source = record.provenance[0]
        key = (
            source.provider,
            source.release,
            source.record_id,
            source.revision,
            source.field_locator if field_scoped else None,
            json.dumps(
                record.model_dump(mode="json", exclude={"provenance"}), sort_keys=True
            ),
        )
        previous = unique.get(key)
        if previous is None:
            unique[key] = record
        else:
            provenance = list(previous.provenance)
            provenance.extend(
                item for item in record.provenance if item not in provenance
            )
            unique[key] = previous.model_copy(update={"provenance": provenance})
    return list(unique.values())
