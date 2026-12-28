import asyncio
import os

import pytest
from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session

from ep_mcp.adapters.ep_coverage import COVERAGE_OPERATION, OfflineEPCoverageProvider
from ep_mcp.config import ServerConfig
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.server import open_server
from ep_mcp.services.coordinates import transform
from ep_mcp.tools.registration import Publication

NAME = "check_ep_coverage"
FIXTURE_QUERY = {
    "instrument": "FXT",
    "ra_deg": 2,
    "dec_deg": -4,
    "start_time": "2026-01-01T00:00:00Z",
    "end_time": "2026-01-01T00:10:00Z",
}


def test_coverage_tool_offline_preserves_scope_and_pagination(monkeypatch):
    replay = OfflineEPCoverageProvider(fixture=True).query_coverage

    async def replay_coverage(_provider, query):
        return await replay(query)

    monkeypatch.setattr(OfflineEPCoverageProvider, "query_coverage", replay_coverage)
    monkeypatch.setattr(
        Publication, "_withhold_synthetic", staticmethod(lambda reply, details: False)
    )

    async def run():
        async with open_server(ServerConfig(archive_mode="offline")) as server:
            async with create_connected_server_and_client_session(server) as client:
                tool = next(
                    tool
                    for tool in (await client.list_tools()).tools
                    if tool.name == NAME
                )
                assert tool.annotations and tool.annotations.readOnlyHint
                assert tool.outputSchema is not None
                Draft202012Validator.check_schema(tool.outputSchema)

                async def call_overrides(**overrides):
                    reply = await client.call_tool(NAME, FIXTURE_QUERY | overrides)
                    body = reply.structuredContent
                    Draft202012Validator(tool.outputSchema).validate(body)
                    assert isinstance(body, dict)
                    if body["status"] != "invalid_input":
                        assert body["synthetic"]
                    return body

                body = await call_overrides()
                result = body["result"]
                assert body["status"] == "ok" and result["source"] == "fixture"
                assert result["query"]["frame"] == "ICRS"
                coverage = result["coverage"]
                assert coverage["assessment_scope"] == "public_data"
                assert (
                    len(coverage["items"]) == 2
                    and coverage["covered_wall_time_s"] == 180
                )

                body = await call_overrides(page_size=1)
                assert body["status"] == "partial" and not body["result"]["truncated"]
                coverage = body["result"]["coverage"]
                assert coverage["result_complete"] and coverage["page"]["has_more"]
                final = await call_overrides(
                    page_size=1, cursor=coverage["page"]["next_cursor"]
                )
                assert (
                    final["result"]["coverage"]["covered_wall_time_s"]
                    == coverage["covered_wall_time_s"]
                )
                assert not final["result"]["coverage"]["page"]["has_more"]

                body = await call_overrides(instrument="WXT")
                assert body["status"] == "empty"
                assert body["result"]["coverage"]["coverage_status"] == "unknown"
                assert body["result"]["coverage"]["covered_wall_time_s"] == 0

                body = await call_overrides(instrument="WXT", ra_deg=3)
                assert body["status"] == "partial"
                coverage = body["result"]["coverage"]
                assert (
                    not coverage["result_complete"]
                    and coverage["missing_geometry_count"] == 2
                )
                assert (
                    coverage["covered_wall_time_s"]
                    is coverage["matched_observations"]
                    is None
                )
                assert coverage["items"][0]["version"] is None

                body = await call_overrides(ra_deg=4)
                assert body["status"] == "unavailable"
                assert body["result"]["status"] == "not_captured"
                assert body["result"]["coverage"] is None

                assert (await call_overrides(frame="FK5_J2000"))[
                    "status"
                ] == "invalid_input"
                assert (await call_overrides(tdic_token="ignored"))[
                    "status"
                ] == "invalid_input"

    asyncio.run(run())


@pytest.mark.skipif(
    os.getenv("EP_COVERAGE_LIVE") != "1",
    reason="requires opt-in EP public coverage request",
)
@pytest.mark.parametrize(
    "query",
    [
        {
            "instrument": "FXT",
            "ra_deg": 83.633,
            "dec_deg": 22.014,
            "page_size": 2,
            "start_time": "2024-01-25T00:00:00Z",
            "end_time": "2024-02-24T00:00:00Z",
        },
        {
            "instrument": "WXT",
            "ra_deg": 35.879,
            "dec_deg": 22.452,
            "page_size": 1,
            "start_time": "2026-11-17T00:00:00Z",
            "end_time": "2026-11-20T00:00:00Z",
        },
        # Recent WXT detections from GCN Circulars 46343/46356 and 46378/46387.
        {
            "instrument": "WXT",
            "ra_deg": 17.789,
            "dec_deg": 1.794,
            "start_time": "2026-11-22T08:50:00Z",
            "end_time": "2026-11-22T09:10:00Z",
        },
        {
            "instrument": "WXT",
            "ra_deg": 35.546,
            "dec_deg": -0.629,
            "start_time": "2026-11-26T21:50:00Z",
            "end_time": "2026-11-26T22:10:00Z",
        },
    ],
    ids=["FXT", "WXT", "EP261122b", "EP261126a"],
)
def test_live_anonymous_public_coverage_over_mcp(query):
    point = transform(
        EquatorialPosition(
            ra_deg=query["ra_deg"], dec_deg=query["dec_deg"], frame="FK5_J2000"
        ),
        "ICRS",
    )
    query = query | {"ra_deg": point.ra_deg, "dec_deg": point.dec_deg}
    async def run():
        async with open_server(
            ServerConfig(ep_coverage_mode="live", ep_timeout=15)
        ) as server:
            async with create_connected_server_and_client_session(server) as client:
                reply = await client.call_tool(NAME, query)
        assert not reply.isError and isinstance(reply.structuredContent, dict)
        body = reply.structuredContent
        result = body["result"]
        assert result["status"] == "ok", result["detail"] if result else body["status"]
        assert result["upstream_status"] == 200 and result["source"] == "live"
        assert not body["synthetic"] and not result["synthetic"]
        coverage = result["coverage"]
        assert coverage["assessment_scope"] == "public_data"
        assert (
            coverage["mode"] == "observed"
            and coverage["instrument"] == query["instrument"]
        )
        assert result["query"]["frame"] == "ICRS"
        assert result["provenance"]["extraction_method"] == COVERAGE_OPERATION
        assert result["provenance"]["response_sha256"]
        if not coverage["items"] and not coverage["page"]["has_more"]:
            assert coverage["coverage_status"] == "unknown"
        print(
            f"{COVERAGE_OPERATION} anonymous/{coverage['assessment_scope']} "
            f"{coverage['instrument']} HTTP 200 coverage={coverage['coverage_status']} "
            f"windows={len(coverage['items'])} complete={coverage['result_complete']}"
        )

    asyncio.run(run())
