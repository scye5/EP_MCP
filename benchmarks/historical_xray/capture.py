"""Capture bounded processed catalogue, limit and coverage outputs."""

import argparse
import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path

from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.mission_tables import (
    ErositaCatalogueProvider,
    RosatCoverageProvider,
    RosatPleiadesProvider,
)
from ep_mcp.adapters.providers import XRayArchiveProvider
from ep_mcp.adapters.xray_surveys import (
    ErositaLimitProvider,
    ErositaProvider,
    RosatPointedProvider,
    RosatProvider,
)
from ep_mcp.models.archive import Cone

from .cases import load_manifest


async def capture(output: Path, case_id: str | None = None) -> None:
    manifest = load_manifest()
    selected = [case for case in manifest.cases if case_id in (None, case.id)]
    if not selected:
        raise ValueError("unknown case ID")
    policy = HttpPolicy(total_seconds=24, retries=1)
    async with AsyncExitStack() as stack:
        readers: dict[str, XRayArchiveProvider] = {
            "2rxs": await stack.enter_async_context(
                RosatProvider(limit=8, policy=policy)
            ),
            "2rxs_tight": await stack.enter_async_context(
                RosatProvider(radius_arcsec=2, limit=8, policy=policy)
            ),
            "2rxp": await stack.enter_async_context(
                RosatPointedProvider(limit=100, policy=policy)
            ),
            "erass1": await stack.enter_async_context(
                ErositaCatalogueProvider("DR1_Main", limit=12, policy=policy)
            ),
            "erass1_tight": await stack.enter_async_context(
                ErositaProvider(radius_arcsec=2, limit=8, policy=policy)
            ),
            "dr2_main": await stack.enter_async_context(
                ErositaCatalogueProvider("DR2_Main", limit=12, policy=policy)
            ),
            "dr2_hard": await stack.enter_async_context(
                ErositaCatalogueProvider("DR2_Hard", limit=12, policy=policy)
            ),
            "dr1_limit": await stack.enter_async_context(
                ErositaLimitProvider(policy=policy)
            ),
            "dr2_limit": await stack.enter_async_context(
                ErositaLimitProvider(release="DR2_eRASSc3", policy=policy)
            ),
            "hiligt_rass": await stack.enter_async_context(
                HiligtProvider("RosatSurvey", policy=policy)
            ),
            "hiligt_erass": await stack.enter_async_context(
                HiligtProvider("eROSITA", policy=policy)
            ),
            "pleiades": await stack.enter_async_context(
                RosatPleiadesProvider(radius_arcsec=2, limit=8, policy=policy)
            ),
        }
        coverage = await stack.enter_async_context(RosatCoverageProvider(policy=policy))
        cases = {}
        for case in selected:
            region = Cone(center=case.position, radius=270, unit="arcsec")
            slots = [key for key in case.operations if key != "rosmaster"]
            measurements = await asyncio.gather(
                *(readers[key].query_history(case.position) for key in slots)
            )
            coverage_query = (
                await coverage.query_coverage(region)
                if "rosmaster" in case.operations
                else None
            )
            cases[case.id] = {
                "measurements": {
                    key: row.model_dump(mode="json")
                    for key, row in zip(slots, measurements, strict=True)
                },
                "coverage": [coverage_query.model_dump(mode="json")]
                if coverage_query
                else [],
            }
            print(
                case.id,
                [
                    (key, row.outcome.status, len(row.items))
                    for key, row in zip(slots, measurements, strict=True)
                ],
                (coverage_query.outcome.status, len(coverage_query.items))
                if coverage_query
                else "",
                flush=True,
            )
    snapshot = {
        "dataset_id": manifest.dataset_id,
        "version": manifest.version,
        "cases": cases,
    }
    output.write_text(
        json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--case")
    args = parser.parse_args()
    asyncio.run(capture(args.output, args.case))


if __name__ == "__main__":
    main()
