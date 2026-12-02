"""Associate retrieved Circulars only on explicit mission trigger identifiers."""

import re
from collections.abc import Iterable

from ep_mcp.models.archive import EventRecord


def associated_circulars(
    notice: EventRecord, circulars: Iterable[EventRecord]
) -> list[str]:
    """Return Circular IDs explicitly citing the same trigger in a mission context."""
    trigger = notice.original.get("trigger")
    mission = notice.original.get("mission")
    if notice.event_type == "EP/WXT alert":
        trigger, mission = notice.name, "wxt"
    if (
        not isinstance(trigger, str)
        or not trigger.isdigit()
        or mission not in ("fermi", "swift", "integral", "wxt")
    ):
        return []
    mission_pattern = {
        "fermi": r"Fermi(?:[ /-]+GBM| Gamma-ray Burst Monitor)",
        "swift": r"Swift(?:[ /-]+BAT)?",
        "integral": r"INTEGRAL",
        "wxt": r"(?:EP[- /])?WXT",
    }[str(mission)]
    pattern = rf"\b{mission_pattern}\b(?:(?!\b(?:Swift|Fermi|INTEGRAL|WXT)\b)[^.!?\n]){{0,220}}?\btrigger(?:\s+(?:ID|number))?\s*[#:=]?\s*{trigger}(?:\.\d+)?(?!\d|\.\d)"
    return [
        str(c.original["circularId"])
        for c in circulars
        if c.event_type == "GCN Circular"
        and "circularId" in c.original
        and re.search(pattern, str(c.original.get("body", "")), re.I)
    ]
