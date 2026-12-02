"""Invented mission records and trigger dates, including later notice revisions."""

import asyncio
import json
from datetime import UTC, datetime
import httpx
import pytest

from ep_mcp.adapters.gcn_notices import ClassicNoticeProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.wxt_notices import SCHEMA, WxtNoticeSnapshot
from ep_mcp.models.archive import TimeWindow, EventRecord
from ep_mcp.services.report_association import associated_circulars


@pytest.mark.parametrize("mission", ["fermi", "swift", "integral"])
def test_trigger_time_revision_and_association(mission):
    def handle(req):
        if req.url.path.endswith(".html"):
            return httpx.Response(
                200,
                text="".join(
                    f"<td><a href=other/{i}.{mission}>{i},0</a></td><td>26/11/18</td><td>01:02:03.40</td>"
                    for i in (123, 456)
                ),
            )
        assert req.url.path == f"/other/123.{mission}"
        return httpx.Response(
            200,
            text=(
                "//////////\nNOTICE_TYPE: invented report\nTRIGGER_NUM: 123\n"
                "NOTICE_DATE: 26/11/20\nGRB_RA: 0d (J2000)\nGRB_DEC: 0d (J2000)\n"
                "GRB_ERROR: 1.2 [arcmin radius, statistical only]\n"
            )
            * 2,
        )

    async def run():
        archive = ClassicNoticeProvider(
            mission,
            limit=1,
            transport=httpx.MockTransport(handle),
            policy=HttpPolicy(interval_seconds=0),
        )
        async with archive:
            stamp = datetime(2026, 11, 18, 1, 2, 3, 400000, tzinfo=UTC)
            window = TimeWindow(start=stamp, end=stamp)
            page = await archive.search_events(window)
            assert page.truncated and page.next_cursor
            assert (
                await archive.search_events(window, name="456", cursor=page.next_cursor)
            ).outcome.status == "invalid_input"
            a, b = page.items
            assert a.provenance[0].record_id != b.provenance[0].record_id
            assert (
                a.epoch.value == stamp.isoformat()
                and a.localization.radius_arcsec == 72
            )
            assert a.localization.confidence is None
            label = {"fermi": "Fermi GBM", "swift": "Swift", "integral": "INTEGRAL"}[
                mission
            ]

            def circular(body):
                return EventRecord(
                    event_type="GCN Circular",
                    original={"circularId": "9", "body": body},
                    provenance=a.provenance,
                )

            assert associated_circulars(
                a,
                [
                    circular(f"{label} trigger 123.456"),
                    circular(f"{label} trigger 1234"),
                ],
            ) == ["9"]
            assert not associated_circulars(
                a,
                [
                    circular(
                        f"{label} cites another mission Swift trigger 123"
                        if mission != "swift"
                        else "Fermi GBM trigger 123"
                    )
                ],
            )

    asyncio.run(run())


def test_wxt_captured_schema_snapshot(tmp_path):
    path = tmp_path / "invented.jsonl"
    obj = {
        "$schema": SCHEMA,
        "trigger_time": "2026-01-01T02:00:00Z",
        "instrument": "WXT",
        "id": ["00123"],
        "ra": 123,
        "dec": 0,
        "ra_dec_error": 0.1,
    }
    path.write_text(
        "\n".join(
            json.dumps(v)
            for v in [
                obj,
                {
                    **obj,
                    "ra_dec_error": [0.1, 0.05, 20],
                    "containment_probability": 0.68,
                },
                {},
            ]
        )
    )
    provider = WxtNoticeSnapshot(path, synthetic=True)
    page = asyncio.run(provider.search_events(name="00123"))
    assert page.outcome.status == "partial" and len(page.warnings) == 1
    a, b = page.items
    assert a.localization.radius_arcsec == 360 and a.localization.confidence == 0.9
    assert b.localization.radius_arcsec is None and b.localization.confidence == 0.68
    assert a.qualification == "Synthetic fixture" and b.original["ra_dec_error"] == [
        0.1,
        0.05,
        20,
    ]
