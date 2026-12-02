"""Synthetic Viewer connections exercise the discrepancy between index and trigger date."""

import asyncio

import httpx

from ep_mcp.adapters.gcn_viewer import GcnViewerProvider
from ep_mcp.models.archive import TimeWindow


def test_filter_continue_and_group():
    async def run():
        window = TimeWindow(start="2022-10-11T10:00:00Z", end="2022-10-11T11:00:00Z")

        def reply(req):
            query = req.url.params["query"]
            if "noticeBodyById" in query:
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "noticeBodyById": {
                                "edges": [
                                    {"node": {"textval": "TITLE: fabricated notice"}}
                                ],
                                "pageInfo": {"hasNextPage": False},
                            }
                        }
                    },
                )
            if "allCirculars" in query:
                assert "evtid:12" in query and "date1" not in query
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "allCirculars": {
                                "edges": [
                                    {
                                        "node": {
                                            "id_": "44",
                                            "cid": 44,
                                            "evtid": 12,
                                            "subject": "follow-up",
                                        }
                                    }
                                ],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    },
                )
            later = "after:" in query
            epoch = "2022-10-11T10:30:00" if later else "2022-10-12T10:30:00"
            node = {
                "id_": "2",
                "evtid": 12,
                "event": "Synthetic",
                "subject": "Synthetic notice",
                "trigger": epoch,
                "date": "2022-10-10",
            }
            return httpx.Response(
                200,
                json={
                    "data": {
                        "allEventNoticeDetails": {
                            "edges": [{"node": node}],
                            "pageInfo": {
                                "hasNextPage": not later,
                                "endCursor": "aGVsbG8=",
                            },
                        }
                    }
                },
            )

        async with GcnViewerProvider(transport=httpx.MockTransport(reply)) as viewer:
            one = await viewer.search_events(window)
            assert one.next_cursor and not one.items and one.truncated
            two = await viewer.search_events(window, cursor=one.next_cursor)
            (notice,) = two.items
            assert (
                notice.original["notice"] == "TITLE: fabricated notice"
                and len(notice.provenance) == 2
            )
            assert (
                notice.epoch.scale == "UTC" and notice.original["date"] == "2022-10-10"
            )
            assert (
                await viewer.search_events(
                    window, name="different", cursor=one.next_cursor
                )
            ).outcome.status == "invalid_input"
            (circular,) = (await viewer.event_circulars(notice.original["evtid"])).items
            assert (
                circular.original["cid"] == 44
                and circular.provenance[0].response_sha256
            )

    asyncio.run(run())


def test_missing_page_metadata_is_incomplete():
    async def run():
        def reply(req):
            return httpx.Response(
                200, json={"data": {"allCirculars": {"edges": [], "totalCount": 12}}}
            )

        async with GcnViewerProvider(transport=httpx.MockTransport(reply)) as viewer:
            return await viewer.event_circulars(12)

    result = asyncio.run(run())
    assert not result.query_complete and result.total_count == 12
    assert result.pagination_supported and result.outcome.detail
