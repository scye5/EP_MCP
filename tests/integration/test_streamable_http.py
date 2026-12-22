"""Exercise the HTTP transport, including isolation of detailed results."""

import pytest
from pathlib import Path
import json
import asyncio
import httpx
from pydantic import SecretStr
from starlette.testclient import TestClient

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AUTH_PATH, CANDIDATES_PATH, LiveEPProvider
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


def test_public_http_profile_without_ep_data(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Public HTTP must not open an authorized EP provider")

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", unexpected)
    monkeypatch.setattr("ep_mcp.server.LiveFXTObservationProvider", unexpected)
    config = parse_config(["--transport", "streamable-http", "--http-public-archives"])
    assert config.ep_mode == "offline" and config.archive_mode == "live"
    assert config.coverage_mode == config.product_mode == config.observation_mode == "live"
    with pytest.raises(ConfigurationError):
        parse_config(["--transport", "streamable-http", "--http-public-archives", "--offline-record-path", str(EXPORT)])
    with TestClient(create_http_app(config, credential=EPCredential(SecretStr("unused-secret"))), base_url="http://localhost:8765") as client:
        headers = {"accept": "application/json, text/event-stream"}
        init = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "public-test", "version": "1"},
        }})
        assert init.status_code == 200
        headers |= {"mcp-session-id": init.headers["mcp-session-id"], "mcp-protocol-version": "2025-11-25"}
        assert client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
        reply = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "ep://capabilities"}})
        state = json.loads(reply.json()["result"]["contents"][0]["text"])
        assert state["live_candidate_metadata"] == "disabled" and not state["local_candidate_snapshot"]
        assert client.delete("/mcp", headers=headers).status_code == 200


def test_private_live_http_uses_owner_credential_only_after_auth(monkeypatch):
    tdic_token = "test-tdic-owner-only"
    access_token = "b" * 32
    seen = []

    def handle(request):
        assert request.headers["tdic-token"] == tdic_token
        seen.append(request.url.path)
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json={"authenticated": True, "user": {"id": 1, "permissions": ["WXT_ACCESS"]}})
        assert request.url.path == CANDIDATES_PATH
        return httpx.Response(200, json=[{"id": 101, "ra": 2, "dec": -4, "obs_id": "02000000001", "detnam": "CMOS1", "obs_time": "2000-01-01T00:01:00", "version": "v1", "instrument": "WXT"}])

    def provider(resolver, query, token, *, policy, expires_at):
        return LiveEPProvider(resolver, query, token, expires_at=expires_at,
                              policy=HttpPolicy(interval_seconds=0, retries=0), transport=httpx.MockTransport(handle))

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", provider)
    config = parse_config(["--transport", "streamable-http", "--http-allow-live-ep", "--ep-mode", "live", "--archive-mode", "offline", "--ep-observation-mode", "offline", "--ep-start-time", "2000-01-01T00:00:00Z", "--ep-end-time", "2000-01-02T00:00:00Z"])
    with pytest.raises(ConfigurationError, match="EP_TDIC_TOKEN"):
        create_http_app(config, access_token=access_token)
    cred = EPCredential(SecretStr(tdic_token))
    with TestClient(create_http_app(config, access_token=access_token, credential=cred), base_url="http://localhost:8765") as client:
        headers = {"accept": "application/json, text/event-stream"}
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "private-live-test", "version": "1"}}}
        assert client.post("/mcp", headers=headers, json=init).status_code == 401
        assert not seen
        headers["authorization"] = f"Bearer {access_token}"
        reply = client.post("/mcp", headers=headers, json=init)
        assert reply.status_code == 200
        headers |= {"mcp-session-id": reply.headers["mcp-session-id"], "mcp-protocol-version": "2025-11-25"}
        assert client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
        reply = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_ep_candidate", "arguments": {"candidate_id": "101"}}})
        data = reply.json()["result"]["structuredContent"]
        assert data["status"] == "ok" and data["ep_mode"] == "live"
        assert tdic_token not in reply.text and access_token not in reply.text
        assert AUTH_PATH in seen and CANDIDATES_PATH in seen
        assert client.delete("/mcp", headers=headers).status_code == 200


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


def test_http_bind_host_for_container(monkeypatch):
    monkeypatch.delenv("EP_HTTP_BIND_HOST", raising=False)
    assert parse_config(["--transport", "streamable-http"]).http_bind_host == "127.0.0.1"
    monkeypatch.setenv("EP_HTTP_BIND_HOST", "0.0.0.0")
    assert parse_config(["--transport", "streamable-http"]).http_bind_host == "0.0.0.0"
    assert parse_config(["--transport", "streamable-http", "--http-bind-host", "127.0.0.1"]).http_bind_host == "127.0.0.1"
    with pytest.raises(ConfigurationError):
        parse_config(["--transport", "streamable-http", "--http-bind-host", "192.168.1.1"])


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
