"""Opt-in NADC protocol and luminosity check using synthetic inputs only."""

import asyncio
import json
import math
import os

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@pytest.mark.skipif(os.getenv("NADC_LIVE") != "1", reason="requires live NADC")
def test_nadc_synthetic_luminosity() -> None:
    async def check() -> None:
        async with streamable_http_client("https://nadc.china-vo.org/ai/mcp") as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                listing = await session.list_tools()
                assert any(t.name == "calculate_physical_constraints" for t in listing.tools)
                result = await session.call_tool("calculate_physical_constraints", {
                    "flux_value": 1e-12, "flux_unit": "erg/s/cm2",
                    "distance_value": 100, "distance_unit": "pc",
                    "flux_source": "synthetic", "distance_source": "synthetic",
                })
                assert not result.isError
                payload = json.loads(result.content[0].text)
                assert payload["status"] == "ok", payload["errors"]
                luminosity = payload["data"]["luminosity"]
                assert luminosity["unit"] == "erg/s"
                expected = 4 * math.pi * (100 * 3.085677581491367e18) ** 2 * 1e-12
                assert luminosity["value"] == pytest.approx(expected, rel=1e-3)

    asyncio.run(asyncio.wait_for(check(), timeout=40))
