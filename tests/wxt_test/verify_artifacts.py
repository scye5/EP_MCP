"""Reconcile persisted MCP replies, exact resource bytes, and Inspector outputs."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from build_candidates import HERE, write_json
from ep_mcp.models.archive import Cone
from ep_mcp.services.coordinates import radius_in
from run_wxt_mcp import (
    LIVE_TARGETS,
    REQUIRED_ARCHIVE_OPERATIONS,
    TOOLS,
    archive_operation,
)


def load(path: Path) -> Any:
    return json.loads(path.read_bytes())


def verify_run(run: Path, candidate_ids: set[str]) -> dict[str, object]:
    summary = load(run / "summary.json")
    assert not summary["failures"] and summary["fatal_error"] is None
    tool_calls: dict[str, Counter[str]] = defaultdict(Counter)
    resources = set()
    resource_hashes: dict[str, str] = {}
    candidate_calls: dict[str, set[str]] = defaultdict(set)
    validation_outcomes: Counter[str] = Counter()
    with (run / "mcp-transcript.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            entry = json.loads(line)
            method = entry["method"]
            if method == "tools/call":
                name = entry["arguments"]["name"]
                body = entry["response"]["structuredContent"]
                tool_calls[name][body["status"]] += 1
                candidate_id, _, _ = entry["case"].rpartition("-")
                if candidate_id in candidate_ids:
                    candidate_calls[name].add(candidate_id)
                for key in ("report_sha256", "dossier_sha256"):
                    result = body["result"] or {}
                    if key in result:
                        resource_hashes[entry["case"]] = result[key]
            elif method == "resources/read":
                key = entry["case"]
                resources.add(key)
                (content,) = entry["response"]["contents"]
                data = (run / "resources" / f"{key}.json").read_bytes()
                assert data == content["text"].encode("utf-8"), key
                if key in resource_hashes:
                    assert hashlib.sha256(data).hexdigest() == resource_hashes.pop(
                        key
                    ), key
                if key.endswith("-validation"):
                    report = json.loads(data)
                    validation_outcomes[report["outcome"]] += 1
                    findings = report["findings"]
                    for field, expected in (
                        ("flux_energy_band_kev", "inferred"),
                        ("pos_err_containment_probability", "confirmed"),
                    ):
                        assert (
                            findings[f"metadata_fields.metadata.{field}"]["status"]
                            == expected
                        )
                    assert findings["numerical_light_curve"]["status"] == "skipped"
                    assert findings["numerical_spectrum"]["status"] == "skipped"

    assert not resource_hashes
    assert tool_calls == summary["tool_statuses"] and tool_calls.keys() == TOOLS
    assert len(resources) == summary["resource_reads"]
    assert len(summary["cases"]) == summary["tool_calls"]
    assert resources == {path.stem for path in (run / "resources").glob("*.json")}
    assert all(
        candidate_calls[name] == candidate_ids
        for name in TOOLS - {"list_ep_candidates"}
    )
    return {
        "targets": len(candidate_ids),
        "tool_calls": summary["tool_calls"],
        "resource_reads": len(resources),
        "assertions_in_run": summary["assertions"],
        "measurement_report_outcomes": dict(validation_outcomes),
    }


def verify_inspector() -> dict[str, object]:
    checks = HERE / "checks"
    inventory = load(checks / "inspector-tools-list.json")
    assert {tool["name"] for tool in inventory["tools"]} == TOOLS
    result = load(checks / "inspector-get-candidate.json")
    assert not result["isError"] and result["structuredContent"]["status"] == "ok"
    assert result["structuredContent"]["result"]["identity"]["id"] == "3181368"
    bad_result = load(checks / "inspector-invalid-candidate-type.json")
    assert (
        bad_result["isError"]
        and bad_result["structuredContent"]["status"] == "invalid_input"
    )
    (resource,) = load(checks / "inspector-capabilities.json")["contents"]
    assert resource["uri"] == "ep://capabilities"
    assert json.loads(resource["text"])["candidate_mode"] == "offline"
    return {
        "listed_tools": len(TOOLS),
        "candidate_id": "3181368",
        "numeric_id_rejected": True,
    }


def verify_same_targets(
    run: Path, baseline: Path, candidate_ids: set[str]
) -> dict[str, object]:
    def cones(directory: Path) -> dict[str, Cone]:
        return {
            key: Cone.model_validate(
                load(directory / "resources" / f"{key}-vet.json")["association"][
                    "region"
                ]
            )
            for key in candidate_ids
        }

    geometry = cones(run)
    assert geometry == cones(baseline)
    assert all(radius_in(cone, "arcsec") == 210 for cone in geometry.values())
    source = load(run / "input_audit.json")["source"]["sha256"]
    assert source == load(baseline / "input_audit.json")["source"]["sha256"]
    return {"source_sha256": source, "same_cones": len(geometry), "radius_arcsec": 210}


def verify_gcn(run: Path, summary: dict, candidate_ids: set[str]) -> dict[str, int]:
    entries = {}
    with (run / "mcp-transcript.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            entry = json.loads(line)
            if (
                entry["method"] == "tools/call"
                and entry["arguments"]["name"] == "search_gcn_context"
            ):
                entries[entry["case"]] = entry
    series = summary["gcn_pagination"]
    assert set(series) == candidate_ids
    for key, pages in series.items():
        first = entries[f"{key}-gcn"]["arguments"]["arguments"]
        assert "cursor" not in first
        seen: set[str] = set()
        cursor = None
        for number, page in enumerate(pages, start=1):
            case = f"{key}-gcn" if number == 1 else f"{key}-gcn-page-{number}"
            entry = entries.pop(case)
            arguments = entry["arguments"]["arguments"]
            assert arguments == (first if number == 1 else {**first, "cursor": cursor})
            body = entry["response"]["structuredContent"]
            result = body["result"] or load(run / "resources" / f"{case}.json")
            (query,) = result["queries"]
            assert number == page["page"] == query["outcome"]["query"]["page"]
            cursor = query["next_cursor"]
            assert cursor == page["next_cursor"]
            ids = [str(item["original"]["circularId"]) for item in query["items"]]
            assert ids == page["record_ids"]
            assert len(ids) == len(set(ids)) and not seen.intersection(ids)
            seen.update(ids)
            assert page["query_complete"] == query["query_complete"]
    assert not entries
    return {
        "gcn_pages": sum(len(pages) for pages in series.values()),
        "gcn_continuations": sum(len(pages) - 1 for pages in series.values()),
        "gcn_terminal_queries": sum(
            pages[-1]["query_complete"] for pages in series.values()
        ),
    }


def verify_live(
    run: Path, baseline: Path | None = None, candidate_ids: set[str] | None = None
) -> dict[str, object]:
    candidate_ids = LIVE_TARGETS if candidate_ids is None else candidate_ids
    summary = load(run / "summary.json")
    source = load(run / "input_audit.json")["source"]
    assert summary["mode"] == "live"
    assert source["rows"] == len(candidate_ids)
    assert {row["id"] for row in source["row_index"]} == candidate_ids
    assert set(summary["target_ids"]) == summary["live_vetting"].keys() == candidate_ids
    result = verify_run(run, candidate_ids)
    completed = 0
    for key, item in summary["live_vetting"].items():
        if not item["complete"]:
            continue
        dossier = load(run / "resources" / f"{key}-vet.json")
        history = dossier["history"]
        queries = (
            dossier["association"]["queries"]
            + dossier["gcn_queries"]
            + history["measurements"]
            + history["coverage"]
        )
        assert REQUIRED_ARCHIVE_OPERATIONS <= {
            archive_operation(q["outcome"]) for q in queries
        }
        assert all(q["query_complete"] for q in queries)
        completed += 1
    result["complete_live_vetting"] = completed
    if baseline:
        result.update(verify_same_targets(run, baseline, candidate_ids))
    if summary.get("gcn_pagination"):
        result.update(verify_gcn(run, summary, candidate_ids))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-run", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate-id", action="append")
    parser.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    if args.live_run:
        candidate_ids = set(args.candidate_id) if args.candidate_id else None
        result = verify_live(args.live_run, args.baseline, candidate_ids)
        write_json(args.live_run / "artifact-verification.json", result)
        if (
            args.require_complete
            and result["complete_live_vetting"] != result["targets"]
        ):
            raise SystemExit(
                "Live archive acceptance did not pass for every requested ID."
            )
    else:
        audit = load(HERE / "input_audit.json")
        source = audit.get("source") or audit["shortcut"]
        candidates = {row["id"] for row in source["row_index"]}
        assert len(candidates) == source["rows"]
        runs = HERE / "runs"
        counts = {
            mode: verify_run(runs / mode, keys)
            for mode, keys in (
                ("offline", candidates),
                ("fixture", {"SIM-001"}),
                ("live", set(load(runs / "live/summary.json")["target_ids"])),
            )
        }
        result = {"runs": counts, "inspector": verify_inspector()}
        write_json(HERE / "checks" / "artifact-verification.json", result)
    print(json.dumps(result, indent=2))
