"""Summarize a local WXT CSV export without exporting candidate rows."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast

Row = dict[str, str | None]
WXT_RADIUS_ARCSEC = Decimal(210)


def timestamp(row: Row) -> datetime:
    time = datetime.fromisoformat(str(row["obs_time"]))
    return time.replace(tzinfo=UTC) if time.tzinfo is None else time.astimezone(UTC)


def number(row: Row, field: str) -> Decimal:
    return Decimal(str(row[field]))


def summarize(path: Path) -> dict[str, object]:
    """Return descriptive metadata and the source file digest for one export."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [cast(Row, row) for row in csv.DictReader(stream)]
    ids = {str(row["id"]) for row in rows}
    if len(ids) != len(rows) or not all(key.isdecimal() for key in ids):
        raise ValueError("Expected unique decimal candidate IDs in the export")

    revisions: dict[tuple[int, str], set[str]] = defaultdict(set)
    for row in rows:
        revisions[int(str(row["obs_id"])), str(row["detnam"])].add(str(row["version"]))
    times = [timestamp(row) for row in rows]
    exposure = [number(row, "exp_time") for row in rows]
    radius = [number(row, "pos_err") * 60 for row in rows]
    sources = Counter(str(row["source_id"]) for row in rows)
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "rows": len(rows),
        "observations": len({obs_id for obs_id, _ in revisions}),
        "observation_detector_groups": len(revisions),
        "groups_with_multiple_versions": sum(len(v) > 1 for v in revisions.values()),
        "rows_by_version": dict(Counter(str(row["version"]) for row in rows)),
        "source_ids": len(sources),
        "repeated_source_ids": sum(n > 1 for n in sources.values()),
        "obs_time_utc_min_max": [min(times).isoformat(), max(times).isoformat()],
        "exp_time_s_min_max": [str(min(exposure)), str(max(exposure))],
        "reported_pos_err_arcsec_min_max": [str(min(radius)), str(max(radius))],
        "reported_pos_err_above_210_arcsec": sum(r > WXT_RADIUS_ARCSEC for r in radius),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="Path to the native WXT CSV export")
    args = parser.parse_args()
    print(json.dumps(summarize(args.export), indent=2, sort_keys=True))
