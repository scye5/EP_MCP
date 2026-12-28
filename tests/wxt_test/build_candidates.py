"""Build an EP MCP snapshot from one locally supplied table."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from zipfile import is_zipfile

from ep_mcp.adapters.ep import Export
from ep_mcp.adapters.table import duplicate_ids, load_table
from ep_mcp.models.observation import SourceContext, SourceObservation
from ep_mcp.services.metadata import MetadataResolver

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "data/wxt_so"
SHORTCUT = DATA / "wxt_so_shortcut.csv"
FULL = DATA / "wxt_so_2026-11-16_2026-11-19.csv"
DEFAULTS = ROOT / "config/scientific_defaults.yaml"


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build(
    source: Path,
    output: Path,
    *,
    candidate_ids: set[str] | None = None,
    serializer: Literal["native", "NotebookQuickToolSO", "unknown"] = "native",
) -> Path:
    """Preserve source cells in the server's existing Export schema."""
    context = SourceContext(
        origin="Local WXT SO export, read for MCP testing",
        release=source.name,
        serializer=serializer,
        instrument="WXT",
        synthetic=False,
        retrieved_at=datetime.now(UTC),
    )
    rows = load_table(source, context, MetadataResolver(DEFAULTS))
    source_row_count = len(rows)
    if candidate_ids is not None:
        rows = [row for row in rows if row.identity.id in candidate_ids]
        missing = candidate_ids - {row.identity.id for row in rows}
        if missing:
            raise ValueError(f"Missing WXT candidate IDs: {', '.join(sorted(missing))}")
    if not rows or duplicate_ids(rows) or any(row.identity.id is None for row in rows):
        raise ValueError("Expected a nonempty snapshot with unique candidate IDs")
    table = rows[0].provenance.table
    assert table is not None
    times = sorted(row.timing.obs_time for row in rows if row.timing.obs_time)
    export = Export(
        context=context,
        records=[
            SourceObservation.model_validate(row.provenance.payload) for row in rows
        ],
    )
    export_path = output / "candidates.json"
    write_json(export_path, export.model_dump(mode="json", exclude_unset=True))
    write_json(
        output / "input_audit.json",
        {
            "source": {
                "filename": source.name,
                "format": "xlsx" if is_zipfile(source) else "csv",
                "sheet": table.sheet,
                "sha256": table.file_sha256,
                "source_rows": source_row_count,
                "rows": len(rows),
                "columns": list(rows[0].provenance.payload),
                "unique_candidate_ids": len({row.identity.id for row in rows}),
                "distinct_observation_ids": len({row.identity.obs_id for row in rows}),
                "distinct_association_source_ids": len(
                    {row.identity.source_id for row in rows}
                ),
                "observed_utc_range": [times[0].isoformat(), times[-1].isoformat()],
                "type_counts": dict(Counter(row.classification.type for row in rows)),
                "version_counts": dict(Counter(row.pipeline.version for row in rows)),
                "normalization_issues": {
                    row.identity.id: row.provenance.issues
                    for row in rows
                    if row.provenance.issues
                },
                "quarantined_candidate_ids": [
                    row.identity.id for row in rows if row.provenance.quarantined
                ],
                "row_index": [
                    {
                        "id": row.identity.id,
                        "source": row.provenance.table.model_dump(mode="json"),
                    }
                    for row in rows
                    if row.provenance.table is not None
                ],
            },
        },
    )
    return export_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SHORTCUT)
    parser.add_argument("--output", type=Path, default=HERE)
    parser.add_argument(
        "--serializer", choices=("native", "NotebookQuickToolSO", "unknown"), default="native",
        help="Use NotebookQuickToolSO for exports of quick-tool arcsecond values.",
    )
    args = parser.parse_args()
    build(args.source, args.output, serializer=args.serializer)
