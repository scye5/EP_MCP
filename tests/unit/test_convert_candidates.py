"""Exercise the public table conversion script and the offline JSON reader."""

import subprocess
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

from ep_mcp.adapters.ep import Export, OfflineEPProvider
from ep_mcp.services.metadata import MetadataResolver

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "examples/convert_candidates.py"


def convert(source: Path, output: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(source), "-o", str(output), *args],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_csv_export_keeps_source_cells_and_selected_row(tmp_path):
    source = tmp_path / "table.csv"
    output = tmp_path / "nested/candidates.json"
    source.write_text(
        "id,source_id,obs_id,ra,dec,pos_err,flux,extra\n"
        "0007,19,00004,35,22,2.5,0,候选体\n"
        "0008,20,00005,36,23,2.6,,\n",
        encoding="utf-8-sig",
    )
    result = convert(source, output, "--candidate-id", "0007")
    assert result.returncode == 0, result.stderr
    export = Export.model_validate_json(output.read_bytes())
    assert export.context.instrument == "WXT"
    assert export.context.serializer == "native" and not export.context.synthetic
    (row,) = export.records
    assert (row.id, row.obs_id, row.pos_err, row.flux) == ("0007", "00004", "2.5", "0")
    assert row.model_extra == {"extra": "候选体"}
    provider = OfflineEPProvider(
        output, MetadataResolver(ROOT / "config/scientific_defaults.yaml")
    )
    observation = provider.get_candidate("0007")
    assert observation and observation.photometry.flux == 0
    assert provider.get_candidate("0008") is None


def test_xlsx_export_requires_sheet_and_keeps_native_types(tmp_path):
    source = tmp_path / "table.xlsx"
    output = tmp_path / "candidates.json"
    workbook = Workbook()
    sheet = workbook.create_sheet("WXT")
    sheet.append(["id", "obs_id", "ra", "dec", "flux"])
    sheet.append([17, "00041", 35.0, 22.5, None])
    workbook.save(source)
    result = convert(source, output)
    assert result.returncode != 0 and "select a sheet" in result.stderr
    assert not output.exists()
    result = convert(source, output, "--sheet", "WXT")
    assert result.returncode == 0, result.stderr
    (row,) = Export.model_validate_json(output.read_bytes()).records
    assert (row.id, row.obs_id, row.dec, row.flux) == (17, "00041", 22.5, None)
    assert "flux" in row.model_fields_set


@pytest.mark.parametrize(
    ("content", "args", "expected"),
    [
        ("id,ra,dec\n101,10,20\n101,11,21\n", (), "Duplicate EP ids"),
        ("id,ra,dec\n,10,20\n", (), "Row 2 has a missing or invalid EP id"),
        (
            "id,ra,dec\n101,10,20\n",
            ("--candidate-id", "102"),
            "Candidate IDs not found",
        ),
    ],
)
def test_invalid_selection_preserves_existing_output(tmp_path, content, args, expected):
    source = tmp_path / "table.csv"
    output = tmp_path / "candidates.json"
    source.write_text(content, encoding="utf-8")
    output.write_bytes(b"existing JSON")
    result = convert(source, output, *args)
    assert result.returncode != 0 and expected in result.stderr
    assert output.read_bytes() == b"existing JSON"
