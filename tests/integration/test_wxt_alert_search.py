"""Exercise public notice configuration and MCP filtering with synthetic test data."""

import json
import secrets

from starlette.testclient import TestClient

from ep_mcp.adapters.wxt_notices import SCHEMA
from ep_mcp.config import parse_config
from ep_mcp.http_transport import create_http_app


def test_mcp_search_public_wxt_capture(tmp_path, monkeypatch):
    capture = tmp_path / "synthetic.jsonl"
    base = {
        "$schema": SCHEMA,
        "id": ["fixture"],
        "trigger_time": "2026-01-01T00:00:00Z",
        "ra": 359.9,
        "dec": 3.0,
        "image_snr": 9.0,
        "ra_dec_error": 0.01,
    }
    notices = [
        base,
        dict(base, **{"$schema": SCHEMA.replace("v7.3.0", "v7.4.0")}, serial_number=2),
        dict(base, **{"$schema": SCHEMA.replace("v7.3.0", "v4.1.0")}, id=["legacy"]),
        dict(base, image_snr=8.9, id=["below"]),
        dict(base, ra=180.0, id=["outside"]),
        dict(base, trigger_time="2025-12-31T23:59:59Z", id=["early"]),
        dict(base, image_snr=None, id=["missing-snr"]),
    ]
    capture.write_text("\n".join(json.dumps(n) for n in notices), encoding="utf-8")
    monkeypatch.setenv("EP_WXT_NOTICES_PATH", str(capture))
    config = parse_config(
        [
            "--transport",
            "streamable-http",
            "--http-public-archives",
            "--archive-mode",
            "offline",
        ]
    )
    secret = secrets.token_urlsafe(32)
    h = {
        "authorization": "Bearer " + secret,
        "accept": "application/json, text/event-stream",
    }
    with TestClient(
        create_http_app(config, access_token=secret), base_url="http://localhost"
    ) as client:

        def send(method, params, ident=None):
            body = {"jsonrpc": "2.0", "method": method, "params": params}
            if ident is not None:
                body["id"] = ident
            response = client.post("/mcp", headers=h, json=body)
            response.raise_for_status()
            return response

        opened = send(
            "initialize",
            dict(
                protocolVersion="2025-11-25",
                capabilities={},
                clientInfo={"name": "test", "version": "1"},
            ),
            1,
        )
        h["mcp-session-id"] = opened.headers["mcp-session-id"]
        send("notifications/initialized", {})
        args = {
            "window": {"start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z"},
            "cone": {
                "center": {"ra_deg": 0.0, "dec_deg": 3.0, "frame": "ICRS"},
                "radius": 0.2,
                "unit": "deg",
            },
            "significance": {
                "minimum": 9,
                "metric": "image_snr",
                "definition": "Image signal to noise ratio",
                "unit": "dimensionless",
            },
        }

        def call(arguments):
            return send(
                "tools/call", dict(name="search_ep_alerts", arguments=arguments), 2
            ).json()["result"]["structuredContent"]

        result = call(args)
        assert result["status"] == "partial"
        page = result["result"]["queries"][0]
        assert [record["name"] for record in page["items"]] == ["fixture", "fixture", "legacy"]
        assert page["items"][1]["original"]["serial_number"] == 2
        assert page["items"][0]["localization"]["radius_arcsec"] == 36
        assert page["items"][0]["provenance"][0]["response_sha256"]
        assert (
            call({**args, "significance": {**args["significance"], "metric": "sigma"}})[
                "status"
            ]
            == "invalid_input"
        )
        assert (
            call(
                {
                    "window": {
                        "start": "2026-01-03T00:00:00Z",
                        "end": "2026-01-04T00:00:00Z",
                    }
                }
            )["status"]
            == "empty"
        )
        capture.unlink()
        assert call(args)["status"] == "unavailable"
