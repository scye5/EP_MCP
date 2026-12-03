"""Check M6.0 benchmark artifacts and hand-derived synthetic references offline."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2] / "docs/scientific_validation"
MANIFEST = "benchmark-manifest.json"
JsonObject = dict[str, Any]


def read(name: str) -> JsonObject:
    document: JsonObject = json.loads((ROOT / name).read_text(encoding="utf-8"))
    return document


def by_id(items: list[JsonObject], key: str) -> dict[str, JsonObject]:
    indexed: dict[str, JsonObject] = {item[key]: item for item in items}
    assert len(indexed) == len(items)
    return indexed


def at_pointer(value: JsonObject, locator: str) -> Any:
    assert locator.startswith("/")
    result: Any = value
    for token in locator[1:].split("/"):
        result = result[token.replace("~1", "/").replace("~0", "~")]
    return result


def test_benchmark_schemas_and_frozen_artifact_digests() -> None:
    manifest = read(MANIFEST)
    artifacts = by_id(manifest["artifacts"], "id")
    labels = read(artifacts[manifest["reference_labels"]]["uri"])
    for document in (manifest, labels):
        schema = read(document["$schema"])
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(document)

    # Re-labelling a constructed case as observed must fail at both boundaries.
    manifest_schema = Draft202012Validator(read(manifest["$schema"]))
    invalid_case = {**manifest["cases"][0], "partition": "holdout"}
    assert not manifest_schema.is_valid({**manifest, "cases": [invalid_case]})
    label_schema = Draft202012Validator(read(labels["$schema"]))
    invalid_label = {**labels["labels"][0], "basis": "independent_reference"}
    assert not label_schema.is_valid({**labels, "labels": [invalid_label]})

    assert manifest["state"] == "frozen"
    assert labels["dataset_id"] == manifest["dataset_id"]
    assert labels["dataset_version"] == manifest["version"]
    for artifact in artifacts.values():
        assert (
            hashlib.sha256((ROOT / artifact["uri"]).read_bytes()).hexdigest()
            == artifact["sha256"]
        )


def test_synthetic_cases_reference_constructed_inputs_and_never_enter_holdout() -> None:
    manifest = read(MANIFEST)
    artifacts = by_id(manifest["artifacts"], "id")
    cases = by_id(manifest["cases"], "case_id")
    labels = by_id(
        read(artifacts[manifest["reference_labels"]]["uri"])["labels"], "label_id"
    )
    assert {label["case_id"] for label in labels.values()} == cases.keys()
    recipes = read(artifacts["synthetic-recipes"]["uri"])
    assert recipes["origin"] == "synthetic" and recipes["cases"].keys() == cases.keys()
    for case in cases.values():
        assert (
            case["origin"] == "synthetic" and case["partition"] == "synthetic_controls"
        )
        for entry in case["inputs"]:
            artifact = artifacts[entry["artifact_id"]]
            assert (
                entry["role"] == "scenario_recipe" and artifact["access"] == "synthetic"
            )
            assert (
                at_pointer(read(artifact["uri"]), entry["locator"])
                == recipes["cases"][case["case_id"]]
            )
    for label in labels.values():
        assert label["basis"] == "synthetic_construction"
        case = cases[label["case_id"]]
        assert all(
            ref["kind"] == "synthetic_recipe"
            and any(
                ref["uri"] == artifacts[entry["artifact_id"]]["uri"]
                and ref["locator"] == entry["locator"]
                for entry in case["inputs"]
            )
            for ref in label["references"]
        )
    assert labels["synthetic-negative-control.identity"]["value"]["members"] == []
    assert labels["synthetic-incomplete-search.identity"]["value"] is None
    assert labels["synthetic-agn-host-only.event_origin"]["value"] is None


def test_synthetic_numeric_references_from_independent_arithmetic() -> None:
    recipes = read("synthetic-recipes.json")["cases"]
    labels = by_id(read("synthetic-reference-labels.json")["labels"], "label_id")

    def number(case: str, subject: str) -> Decimal:
        return Decimal(str(labels[f"{case}.{subject}"]["value"]["number"]))

    case = "synthetic-ep-metadata"
    native = recipes[case]["native"]
    quick = recipes[case]["quick_tool"]
    assert (
        number(case, "radius")
        == Decimal(str(native["pos_err"])) * 60
        == quick["pos_err"]
    )
    assert (
        number(case, "flux") == Decimal(str(native["flux"])) == Decimal(quick["flux"])
    )
    assert number(case, "frac_flux") == native["frac_flux"] == quick["frac_flux"]

    case = "synthetic-gaia-motion"
    astrometry = recipes[case]
    elapsed = astrometry["comparison_jyear"] - astrometry["reference_jyear"]
    displacement = Decimal(astrometry["pm_ra_cos_dec_mas_per_year"] * elapsed) / 1000
    assert number(case, "east_displacement") == displacement
    sigma = Decimal(astrometry["ra_error_mas"])
    motion_sigma = Decimal(str(astrometry["pmra_error_mas_per_year"]))
    corr = Decimal(str(astrometry["ra_pmra_corr"]))
    variance_mas2 = (
        sigma**2
        + (elapsed * motion_sigma) ** 2
        + 2 * elapsed * corr * sigma * motion_sigma
    )
    assert number(case, "east_variance") == variance_mas2 / 1_000_000
    assert [number(case, f"distance_{q}") for q in ("q16", "q50", "q84")] == astrometry[
        "distance_posterior_quantiles_pc"
    ]

    case = "synthetic-stellar-flare"
    flare = recipes[case]
    baseline = Decimal(str(flare["baseline_erg_cm2_s"]))
    signed_fluence = sum(
        (Decimal(str(row["mean_flux_erg_cm2_s"])) - baseline)
        * (row["end_s"] - row["start_s"])
        for row in flare["bins"]
    )
    assert number(case, "signed_excess_fluence") == signed_fluence

    case = "synthetic-agn-host-only"
    agn = recipes[case]
    assert number(case, "conditional_k_factor") == (
        1 + Decimal(str(agn["redshift"]))
    ) ** (agn["photon_index"] - 2)

    case = "synthetic-historical-detection"
    detection = recipes[case]
    # At photon index 2, each interval spanning a factor of two carries equal energy flux.
    assert detection["historical_band_kev"] == [1, 4] and detection["ep_band_kev"] == [
        1,
        2,
    ]
    assert detection["photon_index"] == 2
    computed_factor = Decimal("0.5")
    assert number(case, "sub_band_conversion") == computed_factor
    assert number(case, "epoch_flux_ratio") == Decimal(
        str(detection["ep_flux_erg_cm2_s"])
    ) / (Decimal(str(detection["historical_flux_erg_cm2_s"])) * computed_factor)

    case = "synthetic-historical-upper-limit"
    limit = recipes[case]
    assert number(case, "ratio_lower_bound") == Decimal(
        str(limit["ep_flux_erg_cm2_s"])
    ) / Decimal(str(limit["limit_erg_cm2_s"]))
    native = labels[f"{case}.native_limit"]
    ratio = labels[f"{case}.ratio_lower_bound"]
    assert (
        native["value"]["relation"] == "less_than"
        and ratio["value"]["relation"] == "greater_than"
    )
    assert (
        native["scope"]["confidence"] == limit["confidence"]
        and "confidence" not in ratio["scope"]
    )
