"""Convert a processed native WXT candidate table into an EP MCP snapshot."""

import argparse
import csv
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile

from openpyxl.utils.exceptions import InvalidFileException

from ep_mcp.adapters.ep import Export
from ep_mcp.adapters.table import duplicate_ids, load_table
from ep_mcp.models.observation import SourceContext, SourceObservation
from ep_mcp.services.metadata import MetadataResolver

DEFAULTS = Path(__file__).resolve().parents[1] / "config/scientific_defaults.yaml"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="UTF-8 CSV or XLSX with native WXT columns"
    )
    parser.add_argument("-o", "--output", type=Path, default=Path("candidates.json"))
    parser.add_argument(
        "--sheet", help="Worksheet name, required for a multi-sheet XLSX"
    )
    parser.add_argument(
        "--candidate-id",
        action="append",
        help="Include this EP id. Repeat to select several.",
    )
    parser.add_argument("--origin", default="Local EP WXT SourceObservation table")
    parser.add_argument(
        "--release", help="Source release label. Defaults to the input filename."
    )
    args = parser.parse_args()

    source, output = args.source, args.output
    if source.suffix.lower() not in {".csv", ".xlsx"}:
        parser.error("Expected a .csv or .xlsx source table.")
    if source.resolve() == output.resolve():
        parser.error("The output must be separate from the source table.")

    try:
        context = SourceContext(
            origin=args.origin,
            release=args.release if args.release is not None else source.name,
            serializer="native",
            instrument="WXT",
            retrieved_at=datetime.now(UTC),
            synthetic=False,
        )
        rows = load_table(source, context, MetadataResolver(DEFAULTS), sheet=args.sheet)
        selected = set(args.candidate_id or [])
        if selected:
            rows = [row for row in rows if row.identity.id in selected]
            missing = selected - {row.identity.id for row in rows}
            if missing:
                raise ValueError(
                    f"Candidate IDs not found: {', '.join(sorted(missing))}"
                )
        if not rows:
            raise ValueError("The source table contains no candidate rows.")
        for row in rows:
            if row.identity.id is None:
                assert row.provenance.table is not None
                raise ValueError(
                    f"Row {row.provenance.table.row} has a missing or invalid EP id."
                )
        duplicates = duplicate_ids(rows)
        if duplicates:
            raise ValueError(
                f"Duplicate EP ids in the selected rows: {', '.join(sorted(duplicates))}"
            )

        export = Export(
            context=context,
            records=[
                SourceObservation.model_validate(row.provenance.payload) for row in rows
            ],
        )
        data = json.dumps(
            export.model_dump(mode="json", exclude_unset=True),
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=output.parent,
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(data + "\n")
            temporary.replace(output)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    except KeyError:
        parser.error(f"Worksheet {args.sheet!r} was not found.")
    except (OSError, ValueError, csv.Error, BadZipFile, InvalidFileException) as exc:
        parser.error(str(exc))

    print(f"Wrote {len(rows)} candidates to {output}")
    quarantined = sum(row.provenance.quarantined for row in rows)
    if quarantined:
        print(
            f"{quarantined} candidates have quarantined fields. Review them in EP MCP.",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
