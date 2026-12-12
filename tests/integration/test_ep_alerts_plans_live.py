"""Live Swagger evidence for registered EP alert tools and the plan boundary."""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.adapters.live_ep import ORIGIN

pytestmark = pytest.mark.skipif(
    os.getenv("EP_ALERT_PLAN_VERIFY_LIVE") != "1",
    reason="requires opt-in live EP and GCN requests",
)

POLICY = HttpPolicy(total_seconds=15, max_bytes=500_000, retries=0)
COVERAGE_PATH = "/ep/api/science/coverage/query"


def test_live_alert_evidence_and_planning_boundary():
    async def run():
        async with ArchiveHTTP(
            ORIGIN, POLICY, accept_cookies=False, trust_env=False
        ) as ep:
            document = json.loads(await ep.get("/ep/openapi/openapi.json"))
            assert document["paths"][COVERAGE_PATH]["post"]["operationId"] == (
                "science_mcp_coverage_query_post"
            )
            mode = document["components"]["schemas"]["CoverageBody"]["properties"][
                "mode"
            ]
            assert mode["default"] == "observed"
            print(
                "GET /ep/openapi/openapi.json anonymous HTTP 200; coverage mode is observed"
            )

            # EP250802a follow-up coordinates from GCN Circular 41257.
            future = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
            with pytest.raises(ArchiveHTTPError) as denied:
                await ep.post_json(
                    COVERAGE_PATH,
                    {
                        "instrument": "FXT",
                        "mode": "planned",
                        "ra_deg": 303.3308,
                        "dec_deg": 24.8268,
                        "start_time": future.isoformat(),
                        "end_time": (future + timedelta(days=1)).isoformat(),
                        "page_size": 1,
                    },
                )
            assert denied.value.status == 422
            print(f"POST {COVERAGE_PATH} anonymous FXT future/planned HTTP 422")

        async with ArchiveHTTP(
            "https://gcn.nasa.gov", POLICY, accept_cookies=False, trust_env=False
        ) as gcn:
            reports = {}
            for number in (41221, 41257, 45253):
                path = f"/circulars/{number}.json"
                response = await gcn.get_response(
                    path, headers={"Accept": "application/json"}
                )
                assert (
                    response.status == 200
                    and response.content_type == "application/json"
                )
                reports[number] = json.loads(response.body)
                assert reports[number]["circularId"] == number
                print(f"GET {path} anonymous/public GCN Circular HTTP 200")

            detection, follow_up = reports[41221], reports[41257]
            assert detection["eventId"] == follow_up["eventId"] == "EP250802a"
            assert detection["createdOn"] < follow_up["createdOn"]
            for evidence in ("06800000790", "10:37:08 (UTC)", "3.1 arcmin", "90% C.L."):
                assert evidence in detection["body"]
            assert "scheduled" in detection["body"].lower()
            revision = reports[45253]
            assert revision["eventId"] == "EP260729a"
            assert (
                revision["version"] >= 3
                and revision["editedOn"] > revision["createdOn"]
            )

        launch = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "ep_mcp",
                "--archive-mode",
                "offline",
                "--ep-observation-mode",
                "live",
                "--ep-alerts-live",
                "--ep-timeout",
                "15",
            ],
            env={"EP_TDIC_TOKEN": "", "EP_TDIC_TOKEN_EXPIRES_AT": ""},
        )
        async with (
            stdio_client(launch) as (reader, writer),
            ClientSession(
                reader, writer, read_timeout_seconds=timedelta(seconds=25)
            ) as client,
        ):
            await client.initialize()
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert {"get_ep_observation", "search_ep_alerts", "get_ep_alerts"} <= names
            assert "get_ep_observation_plan" not in names
            # The Circular supplies a search position, time, and separate ObsID.
            alert_queries = [
                ("search_ep_alerts", {
                    "window": {"start": "2025-08-02T10:20:00Z", "end": "2025-08-02T11:10:00Z"},
                    "cone": {
                        "center": {"ra_deg": 303.321, "dec_deg": 24.814, "frame": "FK5_J2000"},
                        "radius": 0.1, "unit": "deg",
                    },
                }),
            ]
            for name, query in alert_queries:
                alert = (await client.call_tool(name, query)).structuredContent
                assert alert is not None and alert["status"] == "unavailable"
                assert alert["result"] == {"status": "unsupported", "items": None}
                assert not alert["synthetic"]

            alert = (await client.call_tool("get_ep_alerts", {
                "obs_id": "06800000790", "sources": ["gcn"],
            })).structuredContent
            assert alert is not None and alert["status"] in ("ok", "partial")
            reports = alert["result"]["sources"][0]["items"]
            report = next(report for report in reports if report["publication_id"] == "41221")
            assert report["position"]["ra_deg"] == 303.321
            assert report["pos_err"]["reported_radius"] == 3.1

            alert = (await client.call_tool("get_ep_alerts", {
                "name": "EP240408a", "sources": ["atel"],
                "window": {"start": "2024-04-12T00:00:00Z", "end": "2024-04-13T00:00:00Z"},
            })).structuredContent
            assert alert is not None and alert["status"] in ("ok", "partial")
            reports = alert["result"]["sources"][0]["items"]
            assert any(report["publication_id"] == "16584" for report in reports)

            # The two-flare WXT observation of EP240305a (doi:10.1093/mnras/stag1138).
            reply = await client.call_tool(
                "get_ep_observation",
                {
                    "instrument": "WXT",
                    "obs_id": "13600005096",
                    "detnam": "CMOS19",
                },
            )
            result = reply.structuredContent["result"]
            assert result["upstream_status"] == 200 and not result["synthetic"]
            assert result["navigation"]["all_versions"]
            assert result["navigation_access_scope"] == "release_unverified"
            print(
                "get_ep_observation anonymous WXT 13600005096/CMOS19 HTTP 200 version navigation"
            )

    asyncio.run(run())
