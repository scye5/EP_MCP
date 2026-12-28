"""Network-free session controls. The optional data test uses only the authorized WXT export."""

import json
import runpy
import secrets
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from ep_mcp.config import ConfigurationError, parse_config
from ep_mcp.http_transport import create_http_app

ORIGIN = "https://159.226.170.75:30765"
EXPORT = Path(__file__).parents[1] / "wxt_test" / "candidates.json"


def connect(client, key=None):
    headers = {
        "accept": "application/json, text/event-stream",
    }
    if key:
        headers["authorization"] = "Bearer " + key
    r = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "ep-runtime", "version": "1"},
            },
        },
    )
    assert r.status_code == 200
    headers.update(
        {
            "mcp-session-id": r.headers["mcp-session-id"],
            "mcp-protocol-version": "2025-11-25",
        }
    )
    assert (
        client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        ).status_code
        == 202
    )
    return headers


def rpc(client, headers, method, params):
    r = client.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": method, "params": params},
    )
    assert r.status_code == 200
    return r.json()


def call(client, headers, name, **args):
    return rpc(client, headers, "tools/call", {"name": name, "arguments": args})[
        "result"
    ]["structuredContent"]


def test_public_http_testing(monkeypatch):
    monkeypatch.delenv("EP_HTTP_ALLOWED_NETWORKS", raising=False)
    args = [
        "--transport",
        "streamable-http",
        "--http-public-test",
        "--http-public-archives",
    ]
    for extra in (
        [],
        ["--http-allowed-network", "0.0.0.0/0"],
        ["--http-allowed-network", "127.0.0.1", "--http-allow-live-ep"],
    ):
        with pytest.raises(ConfigurationError):
            parse_config(args + extra)
    config = parse_config(args + ["--http-allowed-network", "127.0.0.1/32"])
    with pytest.raises(ConfigurationError):
        create_http_app(config, access_token=secrets.token_urlsafe(32))
    base = "http://159.226.170.75:30765"
    with TestClient(
        create_http_app(config), base_url=base, client=("127.0.0.1", 1234)
    ) as c:
        headers = connect(c)
        info = call(c, headers, "get_runtime_config")
        assert info["ep_mode"] == "offline" and info["archive_mode"] == "live"
        assert (
            call(c, headers, "set_runtime_config", ep_mode="live", clear_cache=True)[
                "status"
            ]
            == "denied"
        )
        assert c.get("/authorize").status_code == 404
        assert c.post("/tdic-session").status_code == 404
        assert c.post("/mcp", headers={"authorization": ""}).status_code == 403
        assert c.delete("/mcp", headers=headers).status_code == 200
    with TestClient(
        create_http_app(config), base_url=base, client=("127.0.0.2", 1234)
    ) as c:
        assert (
            c.post("/mcp", headers={"x-forwarded-for": "127.0.0.1"}).status_code == 403
        )


@pytest.mark.parametrize("networks", [None, "", "127.0.0.1/32"])
def test_docker_policy(monkeypatch, networks):
    monkeypatch.setenv(
        "EP_HTTP_TRUSTED_PROXY_ORIGINS", ORIGIN + ",https://159.226.170.75"
    )
    if networks is None:
        monkeypatch.delenv("EP_HTTP_ALLOWED_NETWORKS", raising=False)
    else:
        monkeypatch.setenv("EP_HTTP_ALLOWED_NETWORKS", networks)
    args = [
        "--transport",
        "streamable-http",
        "--http-self-service",
        "--http-allow-live-ep",
    ]
    cfg = parse_config(args)
    assert (cfg.ep_mode, cfg.archive_mode) == ("offline", "live")
    with pytest.raises(ConfigurationError):
        parse_config(args + ["--ep-mode", "fixture"])
    with TestClient(
        create_http_app(cfg), base_url=ORIGIN, client=("127.0.0.1", 1234)
    ) as c:
        assert c.get("/authorize").status_code == 200
        assert (
            c.get("/authorize", headers={"host": "159.226.170.75:30766"}).status_code
            == 403
        )
        assert (
            c.get("/authorize", headers={"host": "127.0.0.1:30766"}).status_code == 403
        )
        assert c.post("/mcp").status_code == 401
        assert c.get("/mcp").status_code == 401
        assert c.delete("/mcp").status_code == 401
        assert c.post("/mcp", headers={"authorization": "Bearer " + secrets.token_urlsafe(32)}).status_code == 401
        assert c.get("/authorize", headers={"origin": "https://example.invalid"}).status_code == 403
    with TestClient(
        create_http_app(cfg), base_url=ORIGIN, client=("::1", 1234)
    ) as c:
        assert c.get("/authorize").status_code == (403 if networks else 200)
        assert c.post("/mcp", headers={"x-forwarded-for": "127.0.0.1"}).status_code == (
            403 if networks else 401
        )
    for invalid in ("0.0.0.0/0", "::/0", ",", "invalid"):
        monkeypatch.setenv("EP_HTTP_ALLOWED_NETWORKS", invalid)
        with pytest.raises(ConfigurationError):
            parse_config(args)


def test_public_host_from_image_defaults(monkeypatch):
    """Exercise MCP SDK Host validation with the URL-derived authority."""
    dockerfile = (Path(__file__).parents[2] / "Dockerfile").read_text()
    prefix = "EP_HTTP_TRUSTED_PROXY_ORIGINS="
    origins = next(
        line.strip()[len(prefix) :]
        for line in dockerfile.splitlines()
        if line.strip().startswith(prefix)
    )
    monkeypatch.setenv("EP_HTTP_TRUSTED_PROXY_ORIGINS", origins)
    monkeypatch.delenv("EP_HTTP_ALLOWED_NETWORKS", raising=False)
    args = ["--transport", "streamable-http", "--http-public-archives"]
    cfg = parse_config(args)
    assert ORIGIN in cfg.http_trusted_proxy_origins
    key = secrets.token_urlsafe(32)
    with TestClient(create_http_app(cfg, access_token=key), base_url=ORIGIN) as client:
        headers = connect(client, key)
        assert client.delete("/mcp", headers=headers).status_code == 200
        rejected = client.post(
            "https://159.226.170.75:30766/mcp",
            headers={
                "authorization": "Bearer " + key,
                "accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert rejected.status_code == 421


def test_no_privilege_escalation():
    cfg = parse_config(
        [
            "--transport",
            "streamable-http",
            "--http-public-archives",
            "--http-trusted-proxy-origin",
            ORIGIN,
        ]
    )
    key = secrets.token_urlsafe(32)
    with TestClient(create_http_app(cfg, access_token=key), base_url=ORIGIN) as c:
        first = connect(c, key)
        second = connect(c, key)
        tools = rpc(c, first, "tools/list", {})["result"]["tools"]
        names = {t["name"] for t in tools}
        assert {
            "get_runtime_config",
            "set_runtime_config",
            "reset_runtime_config",
        } <= names
        assert "screen_ep_candidates" not in names
        info = call(c, first, "get_runtime_config")
        assert info["available_ep_modes"] == ["offline"] and not info["local_snapshot"]
        assert call(c, first, "list_ep_candidates")["status"] == "unavailable"
        switch = "set_runtime_config"
        assert (
            call(c, first, switch, ep_mode="live", clear_cache=True)["status"]
            == "denied"
        )
        assert (
            call(c, first, switch, archive_mode="fixture")["status"] == "invalid_input"
        )
        assert (
            call(c, first, switch, archive_mode="offline", clear_cache="true")["status"]
            == "invalid_input"
        )
        prompt = call(c, first, switch, archive_mode="offline")
        assert (
            prompt["status"] == "confirmation_required"
            and prompt["archive_mode"] == "live"
        )
        assert (
            call(c, first, switch, archive_mode="offline", clear_cache=False)["status"]
            == "ok"
        )
        assert call(c, first, "get_runtime_config")["archive_mode"] == "offline"
        assert call(c, second, "get_runtime_config")["archive_mode"] == "live"
        assert (
            call(c, first, "reset_runtime_config")["status"] == "confirmation_required"
        )
        reset = call(c, first, "reset_runtime_config", clear_cache=True)
        assert reset["archive_mode"] == "live" and reset["retained_modes"] == []


@pytest.mark.skipif(not EXPORT.exists(), reason="requires authorized real WXT export")
def test_real_export_isolation():
    checks = runpy.run_path(str(EXPORT.with_name("run_http_first_five.py")))
    rows = checks["first_five"](EXPORT)
    cfg = parse_config(
        [
            "--transport",
            "streamable-http",
            "--http-allow-real-offline-export",
            "--offline-record-path",
            str(EXPORT),
            "--http-trusted-proxy-origin",
            ORIGIN,
        ]
    )
    key = secrets.token_urlsafe(32)
    with TestClient(create_http_app(cfg, access_token=key), base_url=ORIGIN) as c:
        a, b = connect(c, key), connect(c, key)
        for row in rows:
            candidate = str(row["id"])
            r = call(c, a, "get_ep_candidate", candidate_id=candidate)
            assert (
                r["synthetic"] is False
                and r["ep_mode"] == "offline"
                and r["archive_mode"] == "live"
            )
            assert "EP offline export" in r["data_sources"]
            checks["check_result"](row, "get_ep_candidate", r, {})
            report = call(c, a, "validate_ep_measurements", candidate_id=candidate)
            uri = report["details"]["uri"]
            data = rpc(c, a, "resources/read", {"uri": uri})["result"]["contents"]
            checks["check_result"](
                row, "validate_ep_measurements", report, json.loads(data[0]["text"])
            )

        def readable(h):
            return "result" in rpc(c, h, "resources/read", {"uri": uri})

        assert readable(a) and not readable(b)
        assert (
            call(c, a, "set_runtime_config", archive_mode="offline", clear_cache=False)[
                "status"
            ]
            == "ok"
        )
        assert not readable(a)
        assert call(c, a, "reset_runtime_config", clear_cache=True)["status"] == "ok"
        assert readable(a)
        assert (
            call(c, a, "set_runtime_config", archive_mode="offline", clear_cache=True)[
                "status"
            ]
            == "ok"
        )
        assert call(c, a, "reset_runtime_config", clear_cache=True)["status"] == "ok"
        assert not readable(a)
