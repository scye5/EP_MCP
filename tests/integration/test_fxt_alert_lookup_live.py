"""Opt-in MCP alert lookup for the documented FXT targets."""

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

import pytest
from mcp import types

from ep_mcp.config import parse_config
from ep_mcp.server import open_server


@pytest.mark.skipif(
    os.getenv("EP_FXT_ALERT_VERIFY_LIVE") != "1",
    reason="requires opt-in queries to the public GCN and ATel archives",
)
def test_live_fxt_example_alerts():
    examples = Path(__file__).resolve().parents[2] / "docs/examples/fxt_cand.json"
    records = json.loads(examples.read_text(encoding="utf-8"))["records"]

    async def check():
        config = parse_config(
            ["--ep-mode", "fixture", "--archive-mode", "offline", "--ep-alerts-live"]
        )
        failures = []
        async with open_server(config) as server:
            call = server.request_handlers[types.CallToolRequest]

            async def lookup(arguments):
                response = await call(
                    types.CallToolRequest(
                        params=types.CallToolRequestParams(
                            name="get_ep_alerts", arguments=arguments
                        )
                    )
                )
                assert not response.root.isError
                return response.root.structuredContent["result"]["sources"]

            for record in records:
                window = {
                    "start": record["query"]["start_time"],
                    "end": record["query"]["end_time"],
                }
                selector = {"name": record["name"]}
                sources = await lookup({**selector, "window": window})
                assert [source["source"] for source in sources] == ["gcn", "atel"]
                for source in sources:
                    ids = [item["publication_id"] for item in source["items"] or ()]
                    print(record["name"], source["source"], source["status"], ids)
                    if source["status"] not in {"ok", "empty", "partial"}:
                        failures.append((selector, source["source"], source["detail"]))
                    for item in source["items"] or ():
                        issued = datetime.fromisoformat(item["issued_epoch"]["value"])
                        assert datetime.fromisoformat(window["start"]) <= issued
                        assert issued <= datetime.fromisoformat(window["end"])

                if record["name"] == "EP250802a":
                    assert "41257" in {
                        item["publication_id"] for item in sources[0]["items"] or ()
                    }
                    # The detection Circular publishes the separate, zero-padded ObsID.
                    (gcn,) = await lookup(
                        {
                            "obs_id": "06800000790",
                            "window": window,
                            "sources": ["gcn"],
                        }
                    )
                    detection = next(
                        item
                        for item in gcn["items"] or ()
                        if item["publication_id"] == "41221"
                    )
                    assert detection["obs_id"] == "06800000790"
                    assert detection["pos_err"]["reported_radius"] == 3.1
                    assert detection["trigger_epoch"]["value"] == "2025-08-02T10:37:08Z"
                    print("EP250802a", "ObsID", detection["obs_id"], "GCN 41221")

        assert not failures

    asyncio.run(check())
