"""Synthetic Circulars pages exercising the event-provider boundary."""

import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest

from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.models.archive import TimeWindow

STAMP = datetime(2025, 1, 10, 12, tzinfo=UTC)
WINDOW = TimeWindow(start=STAMP, end=STAMP)


def index_html(total, links=""):
    state = {
        "state": {
            "loaderData": {"routes/circulars._archive._index": {"totalItems": total}}
        }
    }
    return "<script>window.__remixContext = " + json.dumps(state) + ";</script>" + links


def run(handler, call):
    async def check():
        async with GcnProvider(
            limit=1,
            policy=HttpPolicy(interval_seconds=0, retries=0),
            transport=httpx.MockTransport(handler),
        ) as provider:
            await call(provider)

    asyncio.run(check())


def test_continuation_and_exact_submission_time():
    paths = []

    def handler(req):
        paths.append(req.url.path)
        if req.url.path == "/circulars":
            p = int(req.url.params["page"])
            assert req.url.params["query"] == "Synthetic"
            assert req.url.params["startDate"] == "2025-01-09"
            link = req.url.copy_set_param("page", 2).raw_path.decode()
            next_link = (
                f'<a aria-label="Next page" href="{link}"></a>' if p == 1 else ""
            )
            return httpx.Response(
                200,
                text=index_html(2, f'<a href="/circulars/{p}">x</a>{next_link}'),
            )
        i = req.url.path.split("/")[-1][0]
        return httpx.Response(
            200,
            json={
                "circularId": i,
                "subject": "Synthetic",
                "eventId": "example",
                "createdOn": int(STAMP.timestamp() * 1000) + (i == "1"),
            },
        )

    async def call(provider):
        first = await provider.search_events(WINDOW, name="Synthetic")
        assert first.truncated and first.next_cursor and not first.items
        assert first.outcome.status == "partial"
        wrong = await provider.search_events(WINDOW, cursor=first.next_cursor)
        assert wrong.outcome.status == "invalid_input"
        second = await provider.search_events(
            WINDOW, name="Synthetic", cursor=first.next_cursor
        )
        assert (
            second.outcome.status == "ok"
            and not second.truncated
            and not second.next_cursor
        )
        (item,) = second.items
        assert item.original["eventId"] == "example" and item.epoch is None
        assert item.provenance[0].record_id == "2" and second.evidence
        assert paths == [
            "/circulars",
            "/circulars/1.json",
            "/circulars",
            "/circulars/2.json",
        ]

    run(handler, call)


@pytest.mark.parametrize(
    ("html", "status"),
    [
        ("<html>unexpected</html>", "unavailable"),
        (index_html(0), "empty"),
        (index_html(1, '<a href="/circulars/9">x</a>'), "partial"),
        (
            index_html(
                2,
                '<a href="/circulars/9">x</a><a aria-label="Next page" href="//external.example">next</a>',
            ),
            "unavailable",
        ),
    ],
)
def test_empty_malformed_and_failed_detail(html, status):
    def handler(req):
        assert req.url.host == "gcn.nasa.gov"
        return (
            httpx.Response(200, text=html)
            if req.url.path == "/circulars"
            else httpx.Response(503)
        )

    async def call(provider):
        result = await provider.search_events(WINDOW)
        assert result.outcome.status == status and result.outcome.coverage == "unknown"
        assert bool(result.warnings) == (status == "partial")

    run(handler, call)
