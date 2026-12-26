"""Integration tests for the HTTP page, JSON API and Streamable HTTP MCP entry."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import AnyUrl
from starlette.testclient import TestClient

from ep_mcp.web import _default_host, create_app

ROOT = Path(__file__).resolve().parents[2]

FULL_LABEL_COUNTS = {
    "CV-like": 8,
    "XRB-like": 8,
    "excluded-AGN": 2,
    "excluded-flare": 2,
    "insufficient": 10,
}


@pytest.fixture()
def client() -> Iterator[TestClient[Any]]:
    with TestClient(create_app()) as test_client:
        yield test_client


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_index_and_meta(client: TestClient[Any]) -> None:
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "EP 暂现源筛选" in page.text
    assert "fixture" in page.text
    # The page receives the flat /api/screen payload (rows at top level).
    assert "var result = data;" in page.text
    assert "data.result" not in page.text
    assert client.get("/healthz").json() == {"status": "ok"}

    meta = client.get("/api/meta").json()
    assert meta["service"] == "ep-mcp-web"
    assert meta["mode"] == "fixture"
    assert meta["synthetic"] is True
    assert meta["read_only"] is True
    assert meta["transport"] == "streamable-http"
    assert meta["mcp_endpoint"] == "/mcp"
    assert meta["tool_count"] == 23
    assert meta["case_count"] == 30
    assert meta["dataset_id"] == "demo-c-evaluation-v1"
    assert meta["rules_version"] == "0.2"


def test_tools_endpoint(client: TestClient[Any]) -> None:
    payload = client.get("/api/tools").json()
    assert payload["count"] == 23
    names = {tool["name"] for tool in payload["tools"]}
    assert "screen_ep_candidates" in names
    screenshot = next(
        tool for tool in payload["tools"] if tool["name"] == "screen_ep_candidates"
    )
    assert screenshot["description"]
    assert "properties" in screenshot["input_schema"]


def test_screen_endpoint_full_and_filtered(client: TestClient[Any]) -> None:
    full = client.post("/api/screen", json={})
    assert full.status_code == 200
    body = full.json()
    assert body["status"] == "ok"
    assert body["dataset_id"] == "demo-c-evaluation-v1"
    assert body["synthetic"] is True
    assert body["returned"] == 30
    assert body["label_counts"] == FULL_LABEL_COUNTS
    rows = body["rows"]
    assert len(rows) == 30
    assert [row["rank"] for row in rows] == list(range(1, 31))
    first = rows[0]
    assert first["candidate_id"] == "EP-DEMO-007"
    assert first["label"] == "CV-like"
    assert first["crossmatch_decision"] == "reliable_unique"
    assert 0.9 <= first["p_id_best"] <= 1.0
    assert isinstance(first["key_evidence"], list)

    filtered = client.post("/api/screen", json={"labels": ["XRB-like"], "limit": 3})
    assert filtered.status_code == 200
    subset = filtered.json()
    assert subset["returned"] == 3
    assert [row["label"] for row in subset["rows"]] == ["XRB-like"] * 3
    assert subset["label_counts"] == {"XRB-like": 3}

    chosen = client.post(
        "/api/screen", json={"candidate_ids": ["EP-DEMO-019", "EP-DEMO-027"]}
    )
    assert chosen.status_code == 200
    picked = chosen.json()
    assert picked["returned"] == 2
    assert {row["candidate_id"] for row in picked["rows"]} == {
        "EP-DEMO-019",
        "EP-DEMO-027",
    }


def test_screen_endpoint_rejects_invalid_input(client: TestClient[Any]) -> None:
    limit = client.post("/api/screen", json={"limit": 0})
    assert limit.status_code == 400
    assert limit.json()["error"] == "invalid_input"
    assert limit.json()["details"][0]["field"] == "limit"

    unknown_id = client.post("/api/screen", json={"candidate_ids": ["EP-DEMO-999"]})
    assert unknown_id.status_code == 400
    assert unknown_id.json()["error"] == "invalid_input"
    assert "EP-DEMO-999" in unknown_id.json()["details"][0]

    unknown_field = client.post("/api/screen", json={"bogus": 1})
    assert unknown_field.status_code == 400

    not_object = client.post(
        "/api/screen", content=b"[]", headers={"Content-Type": "application/json"}
    )
    assert not_object.status_code == 400

    bad_json = client.post(
        "/api/screen", content=b"{oops", headers={"Content-Type": "application/json"}
    )
    assert bad_json.status_code == 400


def test_default_host_follows_platform_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EP_WEB_HOST", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    assert _default_host() == "127.0.0.1"
    monkeypatch.setenv("PORT", "8000")
    assert _default_host() == "0.0.0.0"
    monkeypatch.setenv("EP_WEB_HOST", "127.0.0.1")
    assert _default_host() == "127.0.0.1"


def test_streamable_http_mcp_endpoint() -> None:
    port = _free_port()
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(ROOT / "src") + (
        os.pathsep + existing if existing else ""
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "ep_mcp.web",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 30.0
        ready = False
        while time.monotonic() < deadline:
            if process.poll() is not None:
                _, stderr = process.communicate()
                pytest.fail(f"web server exited early: {stderr[-2000:]}")
            try:
                if httpx.get(base + "/healthz", timeout=1.0).json() == {
                    "status": "ok"
                }:
                    ready = True
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        assert ready, "web server did not become ready"

        async def check() -> None:
            async with streamable_http_client(base + "/mcp") as (
                read_stream,
                write_stream,
                _,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    initialized = await session.initialize()
                    assert initialized.serverInfo.name == "ep-mcp"
                    listed = await session.list_tools()
                    assert len(listed.tools) == 23
                    assert "screen_ep_candidates" in {
                        tool.name for tool in listed.tools
                    }
                    reply = await session.call_tool(
                        "screen_ep_candidates", {"limit": 3}
                    )
                    assert reply.isError is False
                    body = reply.structuredContent
                    assert body is not None
                    assert body["status"] == "ok"
                    result = body["result"]
                    assert result["returned"] == 3
                    assert result["label_counts"] == {"CV-like": 3}
                    details = body["details"]
                    (resource,) = (
                        await session.read_resource(AnyUrl(details["uri"]))
                    ).contents
                    stored = json.loads(resource.text)
                    assert len(stored["dossiers"]) == 3

        asyncio.run(check())

        page = httpx.get(base + "/", timeout=5.0)
        assert page.status_code == 200
        assert "EP 暂现源筛选" in page.text
        meta = httpx.get(base + "/api/meta", timeout=5.0).json()
        assert meta["tool_count"] == 23
    finally:
        process.terminate()
        try:
            process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
