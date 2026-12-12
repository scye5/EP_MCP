"""Opt-in checks against the EP API for the published EP250802a detection."""

import asyncio
import json
import os
import sys
from datetime import timedelta

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl, SecretStr

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.adapters.live_ep import CANDIDATES_PATH, ORIGIN, wxt_candidate_request
from ep_mcp.config import ServerConfig
from ep_mcp.models.ep_api import CandidateQuery
from ep_mcp.server import open_server

pytestmark = pytest.mark.skipif(
    os.getenv("EP_CANDIDATE_DISCOVERY_VERIFY_LIVE") != "1",
    reason="requires opt-in requests to the live EP candidate endpoint",
)

TOOL = "list_ep_transient_candidates"
OBSID = "06800000790"
# EP team's WXT localization and detection date in GCN Circular 41221.
QUERY = {
    "start": "2025-08-02T00:00:00Z",
    "end": "2025-08-03T00:00:00Z",
    "cone": {
        "center": {"ra_deg": 303.321, "dec_deg": 24.814, "frame": "FK5_J2000"},
        "radius": 0.15,
        "unit": "deg",
    },
}


def test_live_ep250802a_anonymous_boundary_and_mcp_scope():
    async def run():
        wire, _ = wxt_candidate_request(CandidateQuery.model_validate(QUERY))
        assert wire == {
            "start_time": "2025-08-02T00:00:00",
            "end_time": "2025-08-03T00:00:00",
            "ra": "303.321",
            "dec": "24.814",
            "radius": "0.15",
        }
        async with ArchiveHTTP(
            ORIGIN,
            HttpPolicy(total_seconds=15, max_bytes=8_000, retries=0),
            accept_cookies=False,
            trust_env=False,
        ) as http:
            with pytest.raises(ArchiveHTTPError) as denied:
                await http.get_response(
                    CANDIDATES_PATH, wire, headers={"Accept": "application/json"}
                )
        assert denied.value.status == 403
        print(f"GET {CANDIDATES_PATH} anonymous EP250802a HTTP 403")

        server = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "ep_mcp",
                "--archive-mode",
                "offline",
                "--ep-candidate-discovery-live",
            ],
            env={"EP_TDIC_TOKEN": "", "EP_TDIC_TOKEN_EXPIRES_AT": ""},
        )
        async with (
            stdio_client(server) as (reader, writer),
            ClientSession(
                reader, writer, read_timeout_seconds=timedelta(seconds=25)
            ) as client,
        ):
            await client.initialize()
            reply = await client.call_tool(TOOL, QUERY)
            body = reply.structuredContent
            assert (
                body is not None
                and body["status"] == "unavailable"
                and not body["synthetic"]
            )
            result = body["result"]
            assert result["access_state"] == "missing_credential"
            assert (
                result["items"]
                is result["access_scope"]
                is result["upstream_status"]
                is None
            )
            assert result["max_window_days"] == 3 and result["interval"] == "open"
            assert result["pagination_supported"] is False

            boundary = await client.call_tool(
                TOOL, QUERY | {"end": "2025-08-05T00:00:00Z"}
            )
            assert (
                boundary.structuredContent["result"]["access_state"]
                == "missing_credential"
            )
            for changes in ({"end": "2025-08-05T00:00:01Z"}, {"status": "transient"}):
                invalid = await client.call_tool(TOOL, QUERY | changes)
                assert invalid.structuredContent["status"] == "invalid_input"

    asyncio.run(run())


def test_live_ep250802a_authorized_candidates_and_native_ids():
    token = os.getenv("EP_TDIC_TOKEN")
    if not token:
        pytest.skip(
            "requires a local TDIC token with API eligibility and WXT_ACCESS or TA_TOOLS"
        )

    async def run():
        async with (
            open_server(
                ServerConfig(ep_candidate_discovery_live=True, ep_timeout=15),
                credential=EPCredential(SecretStr(token)),
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await client.call_tool(TOOL, QUERY)
            body = reply.structuredContent
            assert body is not None and not body["synthetic"]
            result = body["result"]
            if result is None:
                assert body["details"]
                (resource,) = (
                    await client.read_resource(AnyUrl(body["details"]["uri"]))
                ).contents
                result = json.loads(resource.text)
            assert (
                result["upstream_status"] == 200
                and result["access_scope"] == "authorized"
            )
            assert (
                result["provenance"]["response_sha256"]
                and not result["pagination_supported"]
            )
            assert result["returned_count"] == len(result["items"])
            ids = [
                row["identity"]
                for row in result["items"]
                if row["identity"]["obs_id"] == OBSID
            ]
            assert ids, (
                "EP returned no candidates for the published WXT ObsID in this query."
            )
            for native in ids:
                assert type(native["id"]) is int
                assert native["source_id"] is None or type(native["source_id"]) is int
                assert native["so_id"] is None or type(native["so_id"]) in (int, str)
                assert native["obs_id"] == OBSID
            print(
                f"GET {CANDIDATES_PATH} tdic-token/authorized EP250802a HTTP 200 "
                f"total_rows={result['returned_count']} rows_for_published_obsid={len(ids)}"
            )

    asyncio.run(run())
