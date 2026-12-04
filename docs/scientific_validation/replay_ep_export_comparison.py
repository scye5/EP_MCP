"""Compare the local WXT CSV and XLSX representations without exporting candidate rows."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast

from openpyxl import load_workbook  # type: ignore[import-untyped]

Row = dict[str, str | int | float | datetime | None]
NUMERIC = ("ra", "dec", "pos_err", "flux", "exp_time")
IDENTITY = ("source_id", "obs_id", "detnam", "index_in_det", "version")
WXT_RADIUS_ARCSEC = Decimal(210)


def timestamp(row: Row) -> datetime:
    time = datetime.fromisoformat(str(row["obs_time"]))
    return time.replace(tzinfo=UTC) if time.tzinfo is None else time.astimezone(UTC)


def number(row: Row, field: str) -> Decimal:
    return Decimal(str(row[field]))


def indexed(rows: list[Row]) -> dict[str, Row]:
    index = {str(row["id"]): row for row in rows}
    if len(index) != len(rows) or not all(key.isdecimal() for key in index):
        raise ValueError("Expected unique decimal candidate IDs in each export")
    return index


def summarize(path: Path, rows: list[Row]) -> dict[str, object]:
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


def compare(export: Path, shortcut: Path) -> dict[str, object]:
    with export.open(encoding="utf-8-sig", newline="") as stream:
        full = [cast(Row, row) for row in csv.DictReader(stream)]
    # This file is an XLSX workbook even though its supplied suffix is .csv.
    with shortcut.open("rb") as stream:
        book = load_workbook(stream, read_only=True, data_only=True)
        try:
            contents = book["Sheet1"].values
            header = tuple(str(field) for field in next(contents))
            sample = [
                cast(Row, dict(zip(header, row, strict=True))) for row in contents
            ]
        finally:
            book.close()

    full_by_id = indexed(full)
    sample_by_id = indexed(sample)
    pairs = [
        (sample_by_id[key], full_by_id[key]) for key in sample_by_id.keys() & full_by_id
    ]
    # Excel can store observation and association IDs as numbers, losing leading zeros.
    differences = {
        field: sum(
            int(str(a[field])) != int(str(b[field]))
            if field in {"obs_id", "source_id", "index_in_det"}
            else a[field] != b[field]
            for a, b in pairs
        )
        for field in IDENTITY
    }
    differences["obs_time"] = sum(timestamp(a) != timestamp(b) for a, b in pairs)
    differences.update(
        {
            field: sum(number(a, field) != number(b, field) for a, b in pairs)
            for field in NUMERIC
        }
    )
    return {
        "export": summarize(export, full),
        "shortcut": summarize(shortcut, sample),
        "matched_candidate_ids": len(pairs),
        "mismatched_fields": differences,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("shortcut", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.export, args.shortcut), indent=2, sort_keys=True))
