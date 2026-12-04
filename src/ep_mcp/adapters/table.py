"""Read local EP spreadsheet fixtures without dereferencing product links."""

import csv
import hashlib
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from datetime import date
from io import TextIOWrapper
from pathlib import Path
from zipfile import is_zipfile

from openpyxl import load_workbook  # type: ignore[import-untyped]

from ep_mcp.models.observation import (
    Observation,
    SourceContext,
    SourceObservation,
    TableLocation,
)
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize


def _records(
    rows: Iterable[Sequence[object]],
) -> Iterator[tuple[int, SourceObservation]]:
    iterator = iter(rows)
    headers = tuple(next(iterator, ()))
    if not headers or any(not isinstance(k, str) or not k.strip() for k in headers):
        raise ValueError("expected nonempty column names")
    if len(set(headers)) != len(headers):
        raise ValueError("duplicate column names")
    for number, cells in enumerate(iterator, start=2):
        if all(value is None or value == "" for value in cells):
            continue
        if len(cells) != len(headers):
            raise ValueError(f"row {number} width differs from header")
        payload = {
            key: value.isoformat() if isinstance(value, date) else value
            for key, value in zip(headers, cells, strict=True)
        }
        yield number, SourceObservation.model_validate(payload)


def load_table(
    path: Path,
    context: SourceContext,
    resolver: MetadataResolver,
    *,
    sheet: str | None = None,
    measurement_metadata: MeasurementMetadata | None = None,
) -> list[Observation]:
    """Load one UTF-8 CSV or XLSX sheet. Row numbers count the header as row 1."""
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)

        def project(
            rows: Iterable[Sequence[object]], title: str | None
        ) -> list[Observation]:
            observations = []
            for number, raw in _records(rows):
                record = normalize(raw, context, resolver, measurement_metadata)
                record.provenance.table = TableLocation(
                    filename=path.name, file_sha256=digest, sheet=title, row=number
                )
                observations.append(record)
            return observations

        if is_zipfile(stream):
            workbook = load_workbook(stream, read_only=True, data_only=False)
            try:
                if sheet is None and len(workbook.worksheets) != 1:
                    raise ValueError("select a sheet for a multi-sheet workbook")
                worksheet = workbook[sheet] if sheet else workbook.worksheets[0]
                return project(worksheet.values, worksheet.title)
            finally:
                workbook.close()
        if sheet is not None:
            raise ValueError("CSV input has no worksheets")

        stream.seek(0)
        with TextIOWrapper(stream, encoding="utf-8-sig", newline="") as lines:
            return project(csv.reader(lines, strict=True), None)


def duplicate_ids(records: Iterable[Observation]) -> dict[str, str]:
    """Classify repeated SO keys by source payload within a single snapshot."""
    groups: dict[str, list[str]] = defaultdict(list)
    for record in records:
        if record.identity.id is not None:
            groups[record.identity.id].append(record.provenance.evidence_id)
    return {
        key: "duplicate" if len(set(digests)) == 1 else "conflict"
        for key, digests in groups.items()
        if len(digests) > 1
    }
