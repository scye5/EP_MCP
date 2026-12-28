"""Check bounded HTTP discovery without fetching any scientific data."""

import secrets

from jsonschema import Draft202012Validator
from starlette.testclient import TestClient

from ep_mcp.config import parse_config
from ep_mcp.http_transport import create_http_app


def test_discovery_compression_and_processed_tools():
    token = secrets.token_urlsafe(32)
    config = parse_config(
        [
            "--transport",
            "streamable-http",
            "--http-public-archives",
            "--archive-mode",
            "offline",
        ]
    )
    headers = {
        "authorization": "Bearer " + token,
        "accept": "application/json, text/event-stream",
    }
    with TestClient(
        create_http_app(config, access_token=token), base_url="http://localhost"
    ) as client:

        def send(method, params, request_id=None):
            body = {"jsonrpc": "2.0", "method": method, "params": params}
            if request_id:
                body["id"] = request_id
            response = client.post("/mcp", headers=headers, json=body)
            response.raise_for_status()
            return response

        init = send(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "schema-test", "version": "1"},
            },
            1,
        )
        headers["mcp-session-id"] = init.headers["mcp-session-id"]
        send("notifications/initialized", {})
        headers["accept-encoding"] = "gzip"
        compressed = send("tools/list", {}, 2)
        headers["accept-encoding"] = "identity"
        plain = send("tools/list", {}, 3)
        assert compressed.headers["content-encoding"] == "gzip"
        assert "content-encoding" not in plain.headers
        assert compressed.json()["result"] == plain.json()["result"]
        assert int(compressed.headers["content-length"]) < len(plain.content)
        schemas = {tool["name"]: tool for tool in plain.json()["result"]["tools"]}
        names = schemas.keys()
        for name, args in (
            (
                "list_pipeline_no_match_history",
                dict(
                    start_time="2024-01-01T00:00:00Z", end_time="2024-01-01T01:00:00Z"
                ),
            ),
            ("search_wxt_observations", {"source_id": 1}),
            ("get_ep_measurement_history", {"candidate_id": "1"}),
            ("resolve_ep_target", {"name": "EP240414a"}),
            (
                "get_ep_products",
                {"action": "metadata", "query": {"product_id": "opaque"}},
            ),
            ("get_ep_ta_reviews", {"action": "history", "query": {"so_id": 1}}),
            ("get_ep_first_observation", {"source_id": 1}),
            ("search_wxt_history", {"ra": 1, "dec": 2, "radius_arcsec": 10}),
            (
                "get_ep_products",
                dict(
                    action="processed",
                    query=dict(
                        instrument="FXT",
                        obs_id="08500000026",
                        detnam="FXTB",
                        version="29",
                        product_type="LC",
                    ),
                ),
            ),
            ("get_ep_ta_reviews", {"action": "latest", "query": {"so_ids": [1]}}),
            ("list_recent_wxt_detections", {"limit": 1}),
            ("search_ep_fxt", {"action": "measurements", "query": {"source_id": 1}}),
        ):
            assert name in names
            Draft202012Validator(schemas[name]["inputSchema"]).validate(args)
            result = send("tools/call", {"name": name, "arguments": args}, 4)
            assert (
                result.json()["result"]["structuredContent"]["status"] == "unavailable"
            )
        for group, action, old, query in (
            (
                "get_ep_products",
                "inventory",
                "get_data_inventory",
                {"obs_id": "08500000026"},
            ),
            (
                "get_ep_products",
                "manifest",
                "get_data_product_reference",
                {"obs_id": "08500000026"},
            ),
            (
                "get_ep_products",
                "metadata",
                "get_ep_product_metadata",
                {"product_id": "opaque"},
            ),
            (
                "get_ep_products",
                "processed",
                "get_ep_processed_product",
                {
                    "instrument": "FXT",
                    "obs_id": "08500000026",
                    "detnam": "FXTB",
                    "version": "29",
                    "product_type": "LC",
                },
            ),
            ("get_ep_ta_reviews", "history", "get_ta_history", {"so_id": 1}),
            ("get_ep_ta_reviews", "latest", "get_latest_ta_decisions", {"so_ids": [1]}),
            (
                "search_ep_fxt",
                "observations",
                "search_fxt_observations",
                {"source_id": 1},
            ),
            (
                "search_ep_fxt",
                "measurements",
                "search_measured_fxt_sources",
                {"source_id": 1},
            ),
        ):
            assert old not in names
            arguments = {"action": action, "query": query}
            Draft202012Validator(schemas[group]["inputSchema"]).validate(arguments)
            old_call = send("tools/call", {"name": old, "arguments": query}, 5)
            new_call = send("tools/call", {"name": group, "arguments": arguments}, 6)
            a = old_call.json()["result"]["structuredContent"]
            b = new_call.json()["result"]["structuredContent"]
            Draft202012Validator(schemas[group]["outputSchema"]).validate(b)
            assert {k: v for k, v in a.items() if k != "request_id"} == {
                k: v for k, v in b.items() if k != "request_id"
            }

        invalid = send(
            "tools/call",
            {
                "name": "get_ep_ta_reviews",
                "arguments": {"action": "history", "query": {"so_ids": [1]}},
            },
            7,
        )
        assert (
            invalid.json()["result"]["structuredContent"]["status"] == "invalid_input"
        )
