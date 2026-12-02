"""Opt-in verification of bounded event and date discovery through the shared API."""

import asyncio
import os
from datetime import UTC, datetime

import pytest

from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.adapters.providers import EventArchiveProvider
from ep_mcp.models.archive import TimeWindow


@pytest.mark.skipif(os.getenv("EP_GCN_LIVE") != "1", reason="set EP_GCN_LIVE=1")
@pytest.mark.parametrize("name", ["EP250109a", None])
def test_bounded_circular_discovery(name):
    async def run():
        # Include the follow-up reports in the named search. For the date-only
        # search the padded upstream date can precede the exact local filter.
        window = TimeWindow(
            start=datetime(2025, 1, 9, tzinfo=UTC),
            end=datetime(2025, 1, 11, 23, 59, 59, tzinfo=UTC),
        )
        async with GcnProvider(limit=1 if name else 5) as provider:
            events: EventArchiveProvider = provider
            cursor = None
            ids = []
            for number in range(2):
                page = await events.search_events(
                    None if name else window, name=name, cursor=cursor
                )
                assert page.outcome.status == "partial" and not page.warnings, page
                assert (
                    page.truncated and page.next_cursor and page.next_cursor != cursor
                )
                assert page.outcome.query["page"] == number + 1
                cursor = page.next_cursor
                for item in page.items:
                    submitted = datetime.fromtimestamp(
                        item.original["createdOn"] / 1000, UTC
                    )
                    if not name:
                        assert window.start <= submitted <= window.end
                    if name:
                        assert name.lower() in item.name.lower()
                    ids.append(item.original["circularId"])
            assert ids and len(set(ids)) == len(ids)
            if name:
                assert len(ids) == 2

    asyncio.run(run())
