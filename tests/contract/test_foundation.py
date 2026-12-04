"""Offline checks against the archived interface and versioned M0 policy."""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_projection_coverage():
    schema = json.loads((ROOT / "contracts/ep-openapi.json").read_text())
    assert schema == json.loads((ROOT / "openapi.json").read_text())
    projection = schema["components"]["schemas"]["NotebookQuickToolSO"]
    contract = (ROOT / "docs/EP_DATA_CONTRACT.md").read_text()
    table = contract.split("## NotebookQuickToolSO\n", 1)[1].split("\n## ", 1)[0]
    fields = re.findall(r"^\| `(\w+)` \|", table, re.MULTILINE)
    assert len(fields) == len(set(fields)) == 17
    assert set(fields) == set(projection["properties"])


def test_scientific_policy():
    policy = yaml.safe_load((ROOT / "config/scientific_defaults.yaml").read_text())
    assert policy["confirmed"]["frac_flux"]["range"] == [0, 100]
    assert policy["confirmed_wxt"] == {"adopted_radius_arcsec": 210, "native_pos_err_unit": "arcmin"}
    assert policy["confirmed"]["candidate_id_persistence"] is True
    assert policy["inferred"] == {
        "WXT": {

            "pos_err_containment_probability": 0.90,
            "flux_energy_band_kev": [0.5, 4.0],
        }
    }
    assert all(value is None for value in policy["unknown"].values())


def test_offline_bootstrap():
    config = yaml.safe_load((ROOT / "config/providers.yaml").read_text())["ep"]
    env = dict(line.split("=", 1) for line in (ROOT / ".env.example").read_text().splitlines())
    assert env[config["mode_env"]] == config["default_mode"] == "fixture"
    fixture = config["modes"]["fixture"]
    assert fixture["synthetic"] is True
    assert json.loads((ROOT / fixture["candidate"]).read_text())["provider"] == "synthetic"
    live = config["modes"]["live"]
    assert live["enabled"] is True
    assert env[live["token_env"]] == ""
    assert all(env[key] == "" for key in live["window_env"])


def test_v12_export_field_set():
    inventory = json.loads((ROOT / "contracts/ep-source-observation-inventory-v1.2.json").read_text())
    fields = inventory["fields"]
    assert inventory["report_version"] == "1.2"
    assert len(fields) == len(set(fields)) == 45
    contract = (ROOT / "docs/EP_DATA_CONTRACT.md").read_text()
    mapping = contract.split("## History projection")[0]
    mapped = re.findall(r"^\| `(\w+)` \|", mapping, re.MULTILINE)
    assert sorted(mapped) == sorted(fields)
