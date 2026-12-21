"""Exercise the HTTP transport, including isolation of detailed results."""

import pytest
from pathlib import Path
import json
import asyncio
from starlette.testclient import TestClient

from ep_mcp.config import ConfigurationError, parse_config
from ep_mcp.http_transport import create_http_app
from ep_mcp.server import open_server


EXPORT = Path(__file__).resolve().parents[2] / "src/ep_mcp/adapters/data/synthetic_export.json"


def public_archive_config(path):
    return parse_config([
        "--transport", "streamable-http", "--ep-mode", "offline",
        "--offline-record-path", str(path), "--archive-mode", "live",
        "--ep-coverage-mode", "fixture", "--ep-product-mode", "fixture",
        "--ep-observation-mode", "fixture",
    ])


def test_http_accepts_public_archives_without_live_ep():
    config = public_archive_config(EXPORT)
    assert config.archive_mode == "live" and not config.live_candidate_discovery
    assert create_http_app(config)


def test_http_rejects_real_offline_export(tmp_path):
    payload = json.loads(EXPORT.read_text())
    payload["context"]["synthetic"] = False
    path = tmp_path / "export.json"
    path.write_text(json.dumps(payload))

    async def run():
        async with open_server(public_archive_config(path)):
            pytest.fail("HTTP must reject real EP exports before opening live archives")

    with pytest.raises(ConfigurationError, match="synthetic EP export"):
        asyncio.run(run())


def test_http_real_export_requires_access_token_for_every_request(tmp_path):
    # Synthetic input exercises the non-synthetic export access boundary only.
    payload = json.loads(EXPORT.read_text())
    payload["context"]["synthetic"] = False
    path = tmp_path / "mock-export.json"
    path.write_text(json.dumps(payload))
    config = parse_config([
        "--transport", "streamable-http", "--ep-mode", "offline",
        "--offline-record-path", str(path), "--archive-mode", "offline",
        "--http-allow-real-offline-export",
    ])
    with pytest.raises(ConfigurationError, match="EP_HTTP_ACCESS_TOKEN"):
        create_http_app(config)
    token = "a" * 32
    headers = {"accept": "application/json, text/event-stream"}
    auth = {"x-ep-mcp-access-token": token}
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {},
        "clientInfo": {"name": "offline-export-test", "version": "1"},
    }}
    with TestClient(create_http_app(config, access_token=token), base_url="http://localhost:8765") as client:
        assert client.post("/mcp", headers=headers, json=message).status_code == 401
        assert client.post("/mcp", headers=headers | {"x-ep-mcp-access-token": "wrong"}, json=message).status_code == 401
        response = client.post("/mcp", headers=headers | auth, json=message)
        assert response.status_code == 200
        session = {"mcp-session-id": response.headers["mcp-session-id"], "mcp-protocol-version": "2025-11-25"}
        assert client.post("/mcp", headers=headers | session | auth, json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
        assert client.get("/mcp", headers=headers | session).status_code == 401
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_ep_candidate", "arguments": {"candidate_id": "SIM-001"}}}
        assert client.post("/mcp", headers=headers | session, json=call).status_code == 401
        result = client.post("/mcp", headers=headers | session | auth, json=call).json()["result"]["structuredContent"]
        assert result["status"] == "ok" and result["ep_mode"] == "offline"
        assert not result["synthetic"]
        assert client.delete("/mcp", headers=headers | session).status_code == 401
        assert client.delete("/mcp", headers=headers | session | auth).status_code == 200


def test_http_real_export_allows_public_providers_without_tdic(tmp_path):
    config = parse_config([
        "--transport", "streamable-http", "--ep-mode", "offline", "--archive-mode", "live",
        "--offline-record-path", str(tmp_path / "export.json"), "--http-allow-real-offline-export",
    ])
    assert config.coverage_mode == config.product_mode == "live"
    assert config.observation_mode == "offline" and not config.live_candidate_discovery
    with pytest.raises(ConfigurationError):
        parse_config(["--transport", "streamable-http", "--ep-mode", "offline", "--archive-mode", "live",
                      "--offline-record-path", str(tmp_path / "export.json"), "--http-allow-real-offline-export",
                      "--ep-observation-mode", "live"])


def test_streamable_http_fixture_sessions():
    config = parse_config(["--transport", "streamable-http"])
    headers = {"accept": "application/json, text/event-stream"}

    with TestClient(create_http_app(config), base_url="http://localhost:8765") as client:
        def rpc(method, params, session=None, request_id=1):
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if request_id is not None:
                message["id"] = request_id
            return client.post("/mcp", headers=headers | (session or {}), json=message)

        def initialize():
            response = rpc("initialize", {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "fixture-test", "version": "1"},
            })
            assert response.status_code == 200
            result = response.json()["result"]
            assert result["serverInfo"]["name"] == "ep-mcp"
            assert "tools" in result["capabilities"]
            session = {
                "mcp-session-id": response.headers["mcp-session-id"],
                "mcp-protocol-version": result["protocolVersion"],
            }
            assert rpc("notifications/initialized", {}, session, None).status_code == 202
            return session

        first, second = initialize(), initialize()
        assert first != second
        tools = rpc("tools/list", {}, first).json()["result"]["tools"]
        assert "get_ep_candidate" in {tool["name"] for tool in tools}
        candidate = rpc("tools/call", {
            "name": "get_ep_candidate", "arguments": {"candidate_id": "SIM-001"},
        }, first).json()["result"]["structuredContent"]
        assert candidate["synthetic"] and candidate["status"] == "ok"
        report = rpc("tools/call", {
            "name": "validate_ep_measurements", "arguments": {"candidate_id": "SIM-001"},
        }, first).json()["result"]["structuredContent"]
        uri = report["details"]["uri"]
        assert rpc("resources/read", {"uri": uri}, first).json()["result"]["contents"]
        assert "error" in rpc("resources/read", {"uri": uri}, second).json()
        assert client.delete("/mcp", headers=headers | first).status_code == 200
        assert rpc("tools/list", {}, first).status_code == 404
        assert rpc("tools/list", {}, second).status_code == 200
        assert client.post("/mcp", headers=headers | second | {"origin": "https://example.com"}, json={}).status_code == 403
        assert client.post("/mcp", headers=headers | second | {"host": "example.com"}, json={}).status_code == 421


def test_trusted_proxy_origin_and_host(monkeypatch):
    monkeypatch.setenv("EP_HTTP_TRUSTED_PROXY_ORIGINS", "https://science.china-vo.org")
    config = parse_config(["--transport", "streamable-http"])
    assert config.http_trusted_proxy_origins == ("https://science.china-vo.org",)
    headers = {"accept": "application/json, text/event-stream", "origin": "https://science.china-vo.org"}
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {},
        "clientInfo": {"name": "proxy-test", "version": "1"},
    }}
    with TestClient(create_http_app(config), base_url="http://localhost:8765") as client:
        for host in ("science.china-vo.org", "science.china-vo.org:443"):
            result = client.post("/mcp", headers=headers | {"host": host}, json=message)
            assert result.status_code == 200
            assert client.delete("/mcp", headers=headers | {"host": host, "mcp-session-id": result.headers["mcp-session-id"], "mcp-protocol-version": "2025-11-25"}).status_code == 200
        for host in ("science.china-vo.org.evil.example", "science.china-vo.org:8443"):
            assert client.post("/mcp", headers=headers | {"host": host}, json=message).status_code == 421
        assert client.post("/mcp", headers=headers | {"host": "science.china-vo.org", "origin": "https://evil.example"}, json=message).status_code == 403


@pytest.mark.parametrize("origin", ["https://*", "http://science.china-vo.org", "https://science.china-vo.org/path", "https://user@science.china-vo.org", "https://science.china-vo.org?x=1", "https://science.china-vo.org:0"])
def test_trusted_proxy_origin_rejects_unsafe_values(origin):
    with pytest.raises(ConfigurationError):
        parse_config(["--transport", "streamable-http", "--http-trusted-proxy-origin", origin])


@pytest.mark.parametrize("args", [
    ["--ep-mode", "offline"],
    ["--ep-alerts-live"],
    ["--ep-observation-mode", "live"],
    ["--ep-candidate-discovery-live"],
    ["--http-port", "80"],
])
def test_http_rejects_non_fixture_and_invalid_port(args):
    with pytest.raises(ConfigurationError):
        parse_config(["--transport", "streamable-http", *args])
