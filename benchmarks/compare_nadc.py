"""Opt-in paired public queries. Run uv run python benchmarks/compare_nadc.py --live."""

import argparse
import asyncio
import json
import time
from collections.abc import Awaitable
from contextlib import AsyncExitStack

from ep_mcp.adapters.remote_archive import remote
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.config import ServerConfig
from ep_mcp.models.archive import EquatorialPosition, TimeWindow
from ep_mcp.models.remote_archive import ArchiveEvidence, ArchiveLookup
from ep_mcp.services.remote_archive import lookup


def cases() -> list[ArchiveLookup]:
    crab = EquatorialPosition(ra_deg=83.633, dec_deg=22.0145, frame="ICRS")
    quasar = EquatorialPosition(ra_deg=187.2779, dec_deg=2.0524, frame="ICRS")
    return [
        ArchiveLookup(dataset="rosat_2rxs", position=quasar, radius_arcsec=210),
        ArchiveLookup(dataset="hiligt", position=crab),
        ArchiveLookup(
            dataset="alerts",
            position=EquatorialPosition(ra_deg=79.5, dec_deg=29.2, frame="ICRS"),
            radius_arcsec=3600,
            window=TimeWindow.model_validate(
                dict(start="2024-12-20T00:00:00Z", end="2024-12-22T00:00:00Z")
            ),
        ),
        ArchiveLookup(dataset="allwise", position=crab, radius_arcsec=30),
    ]


async def timed(call: Awaitable[ArchiveEvidence]) -> dict[str, object]:
    start = time.monotonic()
    try:
        async with asyncio.timeout(25):
            result = await call
        payload = result.model_dump(mode="json")
    except Exception as exc:
        payload = {"error": type(exc).__name__}
    return {"seconds": round(time.monotonic() - start, 3), "response": payload}


async def compare(rounds: int) -> None:
    config = ServerConfig(
        ep_mode="offline",
        offline_record_path="docs/examples/candidates.json",
        archive_mode="live",
        nadc_first=False,
        archive_timeout=24,
        archive_cache_seconds=0,
    )
    async with AsyncExitStack() as stack:
        archives = await open_archives(config, stack)
        for i in range(rounds):
            for q in cases():
                # Never let a successful fallback mask an NADC failure.
                a, b = await asyncio.gather(
                    timed(remote(q)), timed(lookup(q, archives))
                )
                print(
                    json.dumps(dict(round=i + 1, dataset=q.dataset, nadc=a, direct=b)),
                    flush=True,
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--rounds", type=int, choices=range(1, 6), default=3)
    asyncio.run(compare(parser.parse_args().rounds))
