"""Exercise the Demo C screening tool through a real MCP client session."""

import asyncio
import json

from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server

XRB_IDS = ("EP-DEMO-001", "EP-DEMO-002", "EP-DEMO-003")
CV_IDS = ("EP-DEMO-007", "EP-DEMO-008", "EP-DEMO-009")
AGN_IDS = ("EP-DEMO-013", "EP-DEMO-014", "EP-DEMO-015")
FLARE_IDS = ("EP-DEMO-016", "EP-DEMO-017", "EP-DEMO-018")


def test_screen_tool_end_to_end():
    async def run():
        async with (
            open_server(ServerConfig()) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            tool = tools["screen_ep_candidates"]
            assert tool.annotations.readOnlyHint is True
            assert tool.inputSchema["additionalProperties"] is False

            reply = await client.call_tool("screen_ep_candidates", {})
            assert not reply.isError
            body = reply.structuredContent
            Draft202012Validator(tool.outputSchema).validate(body)
            assert body["status"] == "ok"
            assert body["synthetic"] is True
            report = body["result"]
            assert report["dataset_id"] == "demo-c-evaluation-v1"
            assert report["total_candidates"] == 30
            assert report["returned"] == 30
            assert report["rules_version"]
            assert any("synthetic" in warning.lower() for warning in report["warnings"])

            rows = report["rows"]
            assert [row["rank"] for row in rows] == list(range(1, 31))
            ranks = [row["rank_score"] for row in rows if row["rank_score"] is not None]
            assert ranks == sorted(ranks, reverse=True)
            # Scored rows are ranked ahead of hard-rule / unscored rows.
            assert [row["rank_score"] is None for row in rows] == sorted(
                row["rank_score"] is None for row in rows
            )
            labels = {row["candidate_id"]: row["label"] for row in rows}
            assert all(labels[source_id] == "XRB-like" for source_id in XRB_IDS)
            assert all(labels[source_id] == "CV-like" for source_id in CV_IDS)
            # EP-DEMO-013 (p_chance_too_high) and EP-DEMO-016 (ambiguous) fail the
            # match-quality gate; the other AGN/flare cases stay excluded.
            assert labels["EP-DEMO-013"] == "insufficient"
            assert labels["EP-DEMO-016"] == "insufficient"
            assert all(labels[source_id] == "excluded-AGN" for source_id in AGN_IDS[1:])
            assert all(labels[source_id] == "excluded-flare" for source_id in FLARE_IDS[1:])
            assert labels["EP-DEMO-019"] == "insufficient"
            assert report["label_counts"]["XRB-like"] == 8
            assert report["label_counts"]["CV-like"] == 8
            # Every row carries at least one human-readable evidence line or
            # an explicit note that evidence was missing.
            assert all(row["key_evidence"] or row["missing_count"] for row in rows)

            (resource,) = (
                await client.read_resource(AnyUrl(body["details"]["uri"]))
            ).contents
            stored = json.loads(resource.text)
            assert stored["report"] == report
            dossiers = {
                item["candidate"]["candidate_id"]: item for item in stored["dossiers"]
            }
            assert len(dossiers) == 30
            best = dossiers["EP-DEMO-001"]
            assert best["verdict"]["label"] == "XRB-like"
            assert best["verdict"]["tier"] == "high_priority"
            assert best["verdict"]["recommended_action"] == "follow_up_now"
            assert best["evidence"] and all(
                record["source"] for record in best["evidence"]
            )
            assert best["crossmatch"]["decision"] == "reliable_unique"
            assert any("r90" in note for note in best["crossmatch"]["assumptions"])
            thin = dossiers["EP-DEMO-019"]
            assert thin["verdict"]["label"] == "insufficient"
            assert thin["verdict"]["recommended_action"] == "obtain_missing_data"
            assert thin["verdict"]["hard_rule_id"] == "S4"
            limited = dossiers["EP-DEMO-023"]
            assert limited["verdict"]["label"] == "insufficient"
            assert limited["missing"] and all(
                item["rules"] for item in limited["missing"]
            )

            filtered = await client.call_tool(
                "screen_ep_candidates",
                {"labels": ["CV-like"], "minimum_score": 90, "limit": 5},
            )
            subset = filtered.structuredContent
            assert subset["status"] == "ok"
            assert subset["result"]["total_candidates"] == 30
            assert subset["result"]["returned"] == len(subset["result"]["rows"]) <= 5
            assert all(
                row["label"] == "CV-like" and (row["score"] or 0) >= 90
                for row in subset["result"]["rows"]
            )

            single = await client.call_tool(
                "screen_ep_candidates", {"candidate_ids": ["EP-DEMO-007"]}
            )
            assert [
                row["candidate_id"]
                for row in single.structuredContent["result"]["rows"]
            ] == ["EP-DEMO-007"]

            missing = await client.call_tool(
                "screen_ep_candidates", {"candidate_ids": ["EP-DEMO-999"]}
            )
            assert missing.isError
            assert missing.structuredContent["status"] == "invalid_input"

            invalid = await client.call_tool("screen_ep_candidates", {"limit": 0})
            assert invalid.isError
            assert invalid.structuredContent["status"] == "invalid_input"

    asyncio.run(run())


def test_screen_tool_filters_to_empty_result():
    async def run():
        async with (
            open_server(ServerConfig()) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await client.call_tool(
                "screen_ep_candidates", {"labels": ["known-XRB"]}
            )
            assert not reply.isError
            body = reply.structuredContent
            assert body["status"] == "empty"
            assert body["result"]["returned"] == 0
            assert body["result"]["rows"] == []

    asyncio.run(run())
