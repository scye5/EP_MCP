"""Capture bounded name records from the existing public catalogue adapters."""

import argparse
import asyncio
import json
from pathlib import Path

from ep_mcp.adapters.ned import NedProvider
from ep_mcp.adapters.simbad import AsyncSimbadProvider

TARGETS = {
    "proxima": ("Proxima Cen", None),
    "trappist": ("TRAPPIST-1", None),
    "ngc1566": ("NGC 1566", "NGC 1566"),
    "ngc404": ("NGC 404", "NGC 404"),
}


async def capture(path: Path) -> None:
    snapshots = {}
    async with (
        AsyncSimbadProvider(mirror="harvard", limit=5) as simbad,
        NedProvider(limit=5) as ned,
    ):
        for key, (sname, nname) in TARGETS.items():
            queries = [simbad.resolve_name(sname)]
            if nname is not None:
                queries.append(ned.resolve_name(nname))
            results = await asyncio.gather(*queries)
            snapshots[key] = {
                r.outcome.provider: r.model_dump(mode="json") for r in results
            }
            print(
                key,
                [(r.outcome.provider, r.outcome.status, len(r.items)) for r in results],
                flush=True,
            )
    path.write_text(
        json.dumps(snapshots, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    asyncio.run(capture(parser.parse_args().output))


if __name__ == "__main__":
    main()
