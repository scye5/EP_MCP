"""Opt-in historical NASA Viewer event association benchmark."""

import asyncio
import os

import pytest

from ep_mcp.adapters.gcn_viewer import GcnViewerProvider
from ep_mcp.models.archive import TimeWindow


@pytest.mark.skipif(os.getenv("EP_GCN_LIVE") != "1", reason="requires live NASA Viewer")
def test_historical_viewer():
    async def run():
        async with GcnViewerProvider(limit=50) as viewer:
            window = TimeWindow(
                start="2022-10-11T10:51:18Z", end="2022-10-11T10:51:20Z"
            )
            page = await viewer.search_events(window)
            pages = [page]
            if page.next_cursor:
                pages.append(
                    await viewer.search_events(window, cursor=page.next_cursor)
                )
            notices = [n for p in pages for n in p.items if n.original["evtid"] == 4124]
            assert notices
            assert any(
                n.localization and "Fermi-GBM" in n.original.get("notice", "")
                for n in notices
            )
            links = await viewer.event_circulars(4124)
            assert any(c.original["cid"] == 32681 for c in links.items)

    asyncio.run(run())
