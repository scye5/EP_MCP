"""Verify public catalogue continuations on the recorded WXT search cones."""

import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from build_candidates import HERE, write_json
from ep_mcp.adapters.gaia import GaiaProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.ned import NedProvider
from ep_mcp.adapters.simbad import AsyncSimbadProvider
from ep_mcp.models.archive import ArchiveQueryResult, Cone, Counterpart
from ep_mcp.services.coordinates import radius_in

ConeSearch = Callable[[Cone], Awaitable[ArchiveQueryResult[Counterpart]]]


def summarize(
    result: ArchiveQueryResult[Counterpart],
    previous: dict,
    *,
    keyset: bool,
) -> dict:
    previous_ids = [item["provenance"][0]["record_id"] for item in previous["items"]]
    ids = [item.provenance[0].record_id for item in result.items]
    requests = [
        {key: vals[0] for key, vals in parse_qs(urlsplit(e.source_url).query).items()}
        for e in result.evidence
        if e.source_url
    ]
    followups = [
        params["QUERY"]
        for params in requests
        if " AND " in params.get("QUERY", "")
        and ("source_id > " in params["QUERY"] or "b.oid > " in params["QUERY"])
    ]
    increasing = ids == sorted(set(ids), key=int) if keyset else None
    hashes = {item.provenance[0].response_sha256 for item in result.items}
    matched = set(previous_ids) & set(ids)
    return {
        "status": result.outcome.status,
        "detail": result.outcome.detail,
        "warnings": result.warnings,
        "returned_count": result.returned_count,
        "total_count": result.total_count,
        "query_complete": result.query_complete,
        "truncated": result.truncated,
        "query_limit": result.query_limit,
        "next_cursor": result.next_cursor,
        "requests": requests,
        "response_sha256": [e.response_sha256 for e in result.evidence],
        "continuation_queries": followups,
        "strictly_increasing_unique_ids": increasing,
        "distinct_responses_with_rows": len(hashes),
        "continuation_verified": bool(followups and increasing and len(hashes) > 1),
        "same_prefix_as_baseline": ids[: len(previous_ids)] == previous_ids,
        "baseline_rows_recovered": len(matched),
        "record_ids": ids,
    }


async def probe(baseline: Path, output: Path) -> None:
    summary = json.loads((baseline / "summary.json").read_bytes())
    baseline_audit = json.loads((baseline / "input_audit.json").read_bytes())
    if summary["mode"] != "live" or len(summary["target_ids"]) != 9:
        raise ValueError("Expected a nine-case live baseline")
    dossiers = {
        key: json.loads((baseline / "resources" / f"{key}-vet.json").read_bytes())
        for key in summary["target_ids"]
    }
    cones = {
        key: Cone.model_validate(dossier["association"]["region"])
        for key, dossier in dossiers.items()
    }
    if any(radius_in(cone, "arcsec") != 210 for cone in cones.values()):
        raise ValueError("Expected the baseline WXT radius of 210 arcseconds")
    cases: dict[str, dict] = {
        key: {"cone": cone.model_dump(mode="json")} for key, cone in cones.items()
    }
    report = {
        "baseline": baseline.name,
        "source_sha256": baseline_audit["source"]["sha256"],
        "target_ids": summary["target_ids"],
        "cases": cases,
    }
    path = output / "catalogue-pagination.json"

    async def collect(name: str, search: ConeSearch, *, keyset: bool) -> None:
        for key, cone in cones.items():
            previous = next(
                q
                for q in dossiers[key]["association"]["queries"]
                if q["outcome"]["provider"] == name
            )
            try:
                async with asyncio.timeout(45):
                    result = await search(cone)
            except TimeoutError:
                cases[key][name] = {"status": "probe_timeout"}
            else:
                cases[key][name] = summarize(result, previous, keyset=keyset)
            write_json(path, report)
            item = cases[key][name]
            print(name, key, item["status"], item.get("returned_count"), flush=True)

    async with (
        GaiaProvider(
            limit=50, page_size=25, policy=HttpPolicy(total_seconds=20)
        ) as gaia,
        AsyncSimbadProvider(limit=50, page_size=25) as simbad,
        NedProvider(limit=250, policy=HttpPolicy(total_seconds=20)) as ned,
    ):
        await asyncio.gather(
            collect("Gaia", gaia.cone_search, keyset=True),
            collect("SIMBAD", simbad.cone_search, keyset=True),
            collect("NED", ned.cone_search, keyset=False),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--baseline", type=Path, default=HERE / "runs/live-nine-recheck"
    )
    parser.add_argument(
        "--output", type=Path, default=HERE / "runs/live-nine-pagination"
    )
    args = parser.parse_args()
    asyncio.run(probe(args.baseline, args.output))
