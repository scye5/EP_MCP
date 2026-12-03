"""Validate the supplied local workbook and independent synthetic CSV cases."""

import ast
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from ep_mcp.adapters.table import duplicate_ids, load_table
from ep_mcp.models.observation import Observation, SourceContext
from ep_mcp.services.metadata import MetadataResolver

ROOT = Path(__file__).resolve().parents[2]
SHORTCUT = ROOT / "data/wxt_so/wxt_so_shortcut.csv"
RESOLVER = MetadataResolver(ROOT / "config/scientific_defaults.yaml")


def context(synthetic):
    return SourceContext(
        origin="local fixture read",
        release="synthetic" if synthetic else SHORTCUT.name,
        serializer="native",
        instrument="WXT",
        retrieved_at=datetime.now(UTC),
        synthetic=synthetic,
    )


def test_workbook_against_native_cells():
    if not SHORTCUT.is_file():
        pytest.skip("requires the maintainer-supplied local EP workbook")
    rows = load_table(SHORTCUT, context(False), RESOLVER)
    fields = json.loads(
        (ROOT / "contracts/ep-source-observation-inventory-v1.2.json").read_text()
    )["fields"]
    with SHORTCUT.open("rb") as stream:
        workbook = load_workbook(stream, read_only=True)
        try:
            header, *cells = workbook["Sheet1"].values
        finally:
            workbook.close()
    assert len(header) == len(fields) == 45 and set(header) == set(fields)
    assert len(rows) == len(cells) == 99
    assert len({row.identity.id for row in rows}) == 99 and not duplicate_ids(rows)
    assert len({row.identity.source_id for row in rows}) == 63
    assert Counter(row.classification.type for row in rows) == {
        "source": 80,
        "cosmic_ray": 8,
        "arm": 2,
        "no_match": 9,
    }
    assert Counter(row.pipeline.version for row in rows) == {"v1": 86, "v2": 13}
    for number, (row, values) in enumerate(zip(rows, cells, strict=True), start=2):
        native = dict(zip(header, values, strict=True))
        prov = row.provenance
        assert not prov.issues and not prov.quarantined and not prov.context.synthetic
        assert prov.table.row == number and prov.table.sheet == "Sheet1"
        assert (
            prov.table.file_sha256
            == "19cef1972120a068c9c32ba25b4d39da79ed1d6e74c6a44ebcfb891652a0fee0"
        )
        assert sorted(prov.locators.values()) == sorted(header)
        assert Observation.model_validate_json(row.model_dump_json()) == row
        for path, key in prov.locators.items():
            section, attribute = path.split(".")
            actual = getattr(getattr(row, section), attribute)
            value = native[key]
            assert prov.payload[key] == (
                value.isoformat() if isinstance(value, datetime) else value
            )
            if value is None:
                assert actual is None
            elif key in {"id", "obs_id", "source_id"}:
                assert actual == str(value)
            elif key == "obs_time":
                assert actual == value.replace(tzinfo=UTC)
            elif key in {"tags", "agent_analysis", "ai_quicklook_alert", "ai_params"}:
                assert actual == ast.literal_eval(value)
            elif key in {
                "image_url",
                "lc_url",
                "light_curve_url",
                "pdf_url",
                "spectrum_url",
            }:
                assert actual.field == key and actual.url == value
            elif isinstance(actual, float):
                assert actual == float(value)
            else:
                assert actual == value
        assert row.products.lc_url.url != row.products.light_curve_url.url
        for key in (
            "native_pos_err_unit",
            "pos_err_containment_probability",
            "flux_energy_band_kev",
        ):
            assert row.metadata[key].status == "inferred" and row.metadata[key].evidence
        for key in (
            "flux_statistic",
            "flux_absorption",
            "physical_duration",
            "candidate_id_persistence",
        ):
            assert (
                row.metadata[key].status == "unknown"
                and row.metadata[key].value is None
            )


def test_synthetic_csv(tmp_path):
    import csv

    path = tmp_path / "invented.csv"
    fields = [
        "id",
        "source_id",
        "obs_id",
        "version",
        "type",
        "tags",
        "ai_params",
        "agent_analysis",
        "ai_quicklook_alert",
        "obs_time",
        "flux",
    ]
    base = [
        "001",
        "shared",
        "0001",
        "v1",
        "future_label",
        '["α"]',
        '{"ok":true}',
        "{'flag': None}",
        "__import__('os').getcwd()",
        "2020-01-01T01:00:00+01:00",
        "",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(
            [base, base, ["002", *base[1:]], ["002", *base[1:3], "v2", *base[4:]]]
        )
    rows = load_table(path, context(True), RESOLVER)
    assert duplicate_ids(rows) == {"001": "duplicate", "002": "conflict"}
    row = rows[0]
    assert row.identity.obs_id == "0001" and row.classification.type == "future_label"
    assert row.photometry.flux is None and row.provenance.payload["flux"] == ""
    assert row.timing.obs_time.isoformat() == "2020-01-01T00:00:00+00:00"
    assert row.classification.tags == ["α"] and row.pipeline.ai_params == {"ok": True}
    assert row.pipeline.agent_analysis == {"flag": None}
    assert row.pipeline.ai_quicklook_alert is None
    assert list(row.provenance.issues) == ["pipeline.ai_quicklook_alert"]
    assert row.provenance.payload["ai_quicklook_alert"] == base[8]


@pytest.mark.parametrize("content", ["id,id\n1,2\n", "id,flux\n1,2,3\n"])
def test_invalid_table_structure(tmp_path, content):
    path = tmp_path / "synthetic.csv"
    path.write_text(content)
    with pytest.raises(ValueError):
        load_table(path, context(True), RESOLVER)
