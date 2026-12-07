#!/usr/bin/env python3
"""Regenerate ``docs/examples/sim-001-dossier.json`` from a live stdio run.

The example is the documented, human-readable dossier for the synthetic
candidate ``SIM-001``. ``tests/integration/test_server_mcp.py`` checks that the
example still matches current output, so it has to be refreshed whenever the
dossier content changes.

Usage::

    uv run python scripts/regenerate_sim001_example.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXAMPLE = ROOT / "docs/examples/sim-001-dossier.json"


async def regenerate(executable: Path, destination: Path) -> None:
    params = StdioServerParameters(
        command=str(executable.resolve()),
        args=["--ep-mode", "fixture", "--archive-mode", "fixture"],
        cwd=str(ROOT),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=60)
        ) as session:
            await session.initialize()
            reply = await session.call_tool("vet_ep_candidate", {"candidate_id": "SIM-001"})
            body = reply.structuredContent or {}
            uri = (body.get("details") or {}).get("uri")
            if not uri:
                raise SystemExit("vet_ep_candidate 未返回 details.uri")
            contents = (await session.read_resource(uri)).contents
            canonical = contents[0].text

    dossier = json.loads(canonical)
    previous = destination.read_text() if destination.exists() else ""
    destination.write_text(
        json.dumps(dossier, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    print(f"wrote {destination.relative_to(ROOT)}  ({len(canonical)} 字符 canonical)")
    print(f"changed: {previous.strip() != destination.read_text().strip()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--executable",
        type=Path,
        default=ROOT / ".venv/bin/ep-mcp",
        help="ep-mcp 可执行文件（默认 .venv/bin/ep-mcp）",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_EXAMPLE)
    args = parser.parse_args()
    if not args.executable.is_file():
        sys.exit(f"找不到可执行文件: {args.executable}")
    asyncio.run(regenerate(args.executable, args.output))
