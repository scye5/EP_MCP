"""Capture bounded public catalogue cones using the project's existing adapters."""

import argparse
import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Literal

from ep_mcp.adapters.gaia import GaiaProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.ned import NedProvider
from ep_mcp.adapters.simbad import AsyncSimbadProvider
from ep_mcp.services.association import association_region
from ep_mcp.services.metadata import MetadataResolver

from .cases import POLICY, load_manifest, observation


async def capture(output: Path, gaia_archive: Literal["esa", "aip"]) -> None:
    manifest = load_manifest()
    resolver = MetadataResolver(POLICY)
    policy = HttpPolicy(total_seconds=40, retries=1)
    async with AsyncExitStack() as stack:
        simbad = await stack.enter_async_context(
            AsyncSimbadProvider(mirror="harvard", limit=manifest.row_budget)
        )
        ned = await stack.enter_async_context(
            NedProvider(limit=manifest.row_budget, policy=policy)
        )
        gaia = await stack.enter_async_context(
            GaiaProvider(archive=gaia_archive, limit=manifest.row_budget, policy=policy)
        )
        cases = {}
        for case in (case for case in manifest.cases if case.origin == "observed"):
            target, search = observation(case, resolver)
            region = association_region(target, search)
            results = await asyncio.gather(
                simbad.cone_search(region),
                ned.cone_search(region),
                gaia.cone_search(region),
            )
            cases[case.id] = {
                "region": region.model_dump(mode="json"),
                "providers": [result.model_dump(mode="json") for result in results],
            }
            print(
                case.id,
                [(r.outcome.provider, r.outcome.status, len(r.items)) for r in results],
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
    parser.add_argument("--gaia-archive", choices=("aip", "esa"), default="aip")
    args = parser.parse_args()
    asyncio.run(capture(args.output, args.gaia_archive))


if __name__ == "__main__":
    main()
