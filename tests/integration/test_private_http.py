"""Offline HTTPS policy tests. All keys, accounts and provider responses are synthetic."""

import asyncio
import hashlib

import httpx
import pytest
from starlette.testclient import TestClient

from ep_mcp import cloud_login, private_http, server
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import (
    AUTH_PATH,
    CANDIDATES_PATH,
    LiveEPError,
    LiveEPProvider,
)
from ep_mcp.adapters.tdic_login import _token
from ep_mcp.config import ConfigurationError, parse_config
from ep_mcp.http_transport import create_http_app, serve_http
from ep_mcp.tools.registration import Publication

ORIGIN = "https://ep.example.org"
A, B = "a" * 43, "b" * 43
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}


def config(tmp_path, *, browser=False):
    path = tmp_path / "keys"
    path.write_text(
        "".join(hashlib.sha256(k.encode()).hexdigest() + "\n" for k in (A, B))
    )
    return parse_config(
        [
            "--transport",
            "streamable-http",
            "--http-allow-live-ep",
            "--ep-mode",
            "live",
            "--archive-mode",
            "offline",
            "--ep-observation-mode",
            "offline",
            "--ep-start-time",
            "2000-01-01T00:00:00Z",
            "--ep-end-time",
            "2000-01-02T00:00:00Z",
            *(["--http-self-service"] if browser else ["--http-user-keys", str(path)]),
            "--http-allowed-network",
            "192.0.2.0/24",
            "--http-trusted-proxy-origin",
            ORIGIN,
        ]
    )


def client(tmp_path, peer="192.0.2.2"):
    return TestClient(
        create_http_app(config(tmp_path)), base_url=ORIGIN, client=(peer, 1234)
    )


def headers(key):
    return {
        "authorization": "Bearer " + key,
        "accept": "application/json, text/event-stream",
    }


def bind(c, key, token, **extra):
    return c.post(
        "/tdic-session",
        headers=headers(key) | {"Content-Type": "application/octet-stream"} | extra,
        content=token,
    )


def test_restrict_ingress(tmp_path, monkeypatch):
    conf = config(tmp_path)
    monkeypatch.delenv("EP_HTTP_TLS_CERT", raising=False)
    monkeypatch.delenv("EP_HTTP_TLS_KEY", raising=False)
    monkeypatch.delenv("EP_TDIC_TOKEN", raising=False)
    with pytest.raises(ConfigurationError, match="HTTPS"):
        asyncio.run(serve_http(conf))
    with pytest.raises(ConfigurationError):
        create_http_app(conf, access_token=A)
    with client(tmp_path, "198.51.100.1") as c:
        assert bind(c, A, "fake", **{"x-forwarded-for": "192.0.2.2"}).status_code == 403
    with client(tmp_path) as c:
        assert (
            c.post(
                "http://ep.example.org/tdic-session",
                headers=headers(A) | {"x-forwarded-proto": "https"},
            ).status_code
            == 403
        )
        assert c.post("/tdic-session").status_code == 401
        assert bind(c, A, "fake", origin="https://bad.example.org").status_code == 403
        assert bind(c, A, "fake", host="localhost").status_code == 403
        assert bind(c, A, "fake", **{"x-ep-mcp-access-token": B}).status_code == 401
        assert bind(c, "c" * 43, "fake").status_code == 401
        assert bind(c, A, "x" * 8193).status_code == 413
        assert c.post("/mcp", headers=headers(A), json=INIT).status_code == 403


def test_lease_isolation(tmp_path, monkeypatch):
    # Permit labeled mock replies in this test so each binding can prove which snapshot it sees.
    monkeypatch.setattr(
        Publication, "_withhold_synthetic", staticmethod(lambda reply, details: False)
    )

    async def verify(credential):
        token = credential.token.get_secret_value()
        if token not in ("mock1", "mock2"):
            raise LiveEPError("authentication", "rejected")
        return private_http.VerifiedTDIC(int(token[-1]), ("WXT_ACCESS",))

    monkeypatch.setattr(private_http, "verify", verify)

    def respond(request):
        n = int(request.headers["tdic-token"][-1])
        if request.url.path == AUTH_PATH:
            return httpx.Response(
                200,
                json={
                    "authenticated": True,
                    "user": {"id": n, "permissions": ["WXT_ACCESS"]},
                },
            )
        assert request.url.path == CANDIDATES_PATH
        return httpx.Response(
            200,
            json=[
                {
                    "id": 100 + n,
                    "ra": 2,
                    "dec": -4,
                    "obs_id": "02000000001",
                    "detnam": "CMOS1",
                    "obs_time": "2000-01-01T00:01:00",
                    "version": "v1",
                    "instrument": "WXT",
                }
            ],
        )

    def provider(resolver, query, token, *, policy, expires_at):
        return LiveEPProvider(
            resolver,
            query,
            token,
            expires_at=expires_at,
            policy=HttpPolicy(interval_seconds=0, retries=0),
            transport=httpx.MockTransport(respond),
        )

    monkeypatch.setattr(server, "LiveEPProvider", provider)
    with client(tmp_path) as c:
        assert bind(c, A, "invalid").status_code == 403
        sessions = []
        for n, key in enumerate((A, B), 1):
            assert bind(c, key, "mock" + str(n)).status_code == 204
            assert bind(c, key, "mock" + str(n)).status_code == 409
            r = c.post("/mcp", headers=headers(key), json=INIT)
            assert r.status_code == 200
            h = headers(key) | {
                "mcp-session-id": r.headers["mcp-session-id"],
                "mcp-protocol-version": "2025-11-25",
            }
            sessions.append(h)
            assert (
                c.post(
                    "/mcp",
                    headers=h,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                ).status_code
                == 202
            )
            call = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "get_ep_candidate",
                    "arguments": {"candidate_id": str(100 + n)},
                },
            }
            r = c.post("/mcp", headers=h, json=call)
            body = r.json()["result"]["structuredContent"]
            assert body["status"] == "ok" and body["synthetic"]
            assert body["result"]["identity"]["id"] == str(100 + n)
            assert "mock" + str(n) not in r.text and key not in r.text
        stolen = sessions[0] | headers(B)
        assert c.post("/mcp", headers=stolen, json=call).status_code == 404
        assert c.delete("/mcp", headers=stolen).status_code == 404
        assert c.delete("/tdic-session", headers=headers(A)).status_code == 204
        assert c.post("/mcp", headers=sessions[0], json=call).status_code == 403
        assert c.post("/mcp", headers=sessions[1], json=call).status_code == 200
        assert bind(c, A, "mock1").status_code == 204
        assert c.post("/mcp", headers=sessions[0], json=call).status_code == 404
        monkeypatch.setattr(private_http, "monotonic", lambda: float("inf"))
        assert c.post("/mcp", headers=sessions[1], json=call).status_code == 403


def test_browser_grants(tmp_path, monkeypatch):
    calls = []

    def respond(request):
        assert request.url.path == AUTH_PATH
        token = request.headers["tdic-token"]
        calls.append(token)
        return httpx.Response(
            200,
            json={
                "authenticated": token.startswith("mock"),
                "user": {
                    "id": 2 if token == "mock2" else 1,
                    "permissions": ["WXT_ACCESS"],
                },
            },
        )

    original = private_http.AuthenticatedTDIC
    monkeypatch.setattr(
        private_http,
        "AuthenticatedTDIC",
        lambda *args, **kw: original(
            *args, **kw, transport=httpx.MockTransport(respond)
        ),
    )

    def provider(resolver, query, token, *, policy, expires_at):
        def handler(request):
            if request.url.path == AUTH_PATH:
                return respond(request)
            assert request.url.path == CANDIDATES_PATH
            return httpx.Response(200, json=[])

        return LiveEPProvider(
            resolver,
            query,
            token,
            expires_at=expires_at,
            policy=HttpPolicy(interval_seconds=0, retries=0),
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(server, "LiveEPProvider", provider)
    with client(tmp_path) as old:
        assert old.get("/authorize").status_code == 404
    app = create_http_app(config(tmp_path, browser=True))
    h = {"origin": ORIGIN, "content-type": "application/octet-stream"}
    with TestClient(app, base_url=ORIGIN, client=("192.0.2.2", 1234)) as c:
        page = c.get("/authorize")
        assert page.status_code == 200 and "no-store" in page.headers["cache-control"]
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert c.post("/authorize", content="mock").status_code == 403
        assert (
            c.post(
                "/authorize",
                headers=h | {"origin": "https://other.invalid"},
                content="mock",
            ).status_code
            == 403
        )
        assert not calls
        assert c.post("/authorize", headers=h, content="invalid").status_code == 403
        r = c.post("/authorize", headers=h, content="mock1")
        assert r.status_code == 200 and len(r.text) == 43 and "mock1" not in r.text
        assert r.headers["cache-control"] == "no-store"
        key = r.text
        assert c.post("/mcp", headers=headers(A), json=INIT).status_code == 401
        anonymous = {"accept": "application/json, text/event-stream"}
        public_session = c.post("/mcp", headers=anonymous, json=INIT)
        assert public_session.status_code == 200
        public_headers = anonymous | {
            "mcp-session-id": public_session.headers["mcp-session-id"],
            "mcp-protocol-version": "2025-11-25",
        }
        assert c.post("/mcp", headers=public_headers, json={
            "jsonrpc": "2.0", "method": "notifications/initialized",
        }).status_code == 202
        listed = c.post("/mcp", headers=public_headers, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        }).json()["result"]["tools"]
        tools = {item["name"]: item for item in listed}
        assert {"search_archive_evidence", "get_ep_products", "search_ep_fxt"} <= tools.keys()
        assert not {"get_ep_ta_reviews", "get_ep_candidate", "list_ep_transient_candidates"} & tools.keys()
        assert "processed" not in str(tools["get_ep_products"]["inputSchema"])
        for name, args, expected in (
            ("get_runtime_config", {}, "ok"),
            ("get_ep_products", {"action": "processed", "query": {}}, "invalid_input"),
            ("get_ep_observation", {"so_id": "123"}, "unavailable"),
        ):
            reply = c.post("/mcp", headers=public_headers, json={
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": name, "arguments": args},
            })
            assert reply.json()["result"]["structuredContent"]["status"] == expected
        assert c.post("/mcp", headers=public_headers | {"authorization": "Bearer " + key},
                      json=INIT).status_code == 404
        session = c.post("/mcp", headers=headers(key), json=INIT)
        assert session.status_code == 200
        assert c.delete("/mcp", headers=anonymous | {
            "mcp-session-id": session.headers["mcp-session-id"],
        }).status_code == 404
        assert c.delete("/tdic-session").status_code == 401
        assert c.post("/authorize", headers=h, content="mock1").status_code == 409
        other = c.post("/authorize", headers=h, content="mock2").text
        assert key != other and len(other) == 43
        stolen = headers(other) | {"mcp-session-id": session.headers["mcp-session-id"]}
        assert c.delete("/mcp", headers=stolen).status_code == 404
        assert c.delete("/tdic-session", headers=headers(key)).status_code == 204
        assert c.post("/mcp", headers=headers(key), json=INIT).status_code == 401
        for _ in range(6):
            assert c.post("/authorize", headers=h, content="invalid").status_code == 403
        assert c.post("/authorize", headers=h, content="mock").status_code == 429


def test_client_no_redirect(monkeypatch):
    monkeypatch.setattr(cloud_login, "load_session", lambda: _token("mock1"))

    def respond(request):
        assert str(request.url) == ORIGIN + "/tdic-session"
        assert request.content == b"mock1"
        return httpx.Response(307, headers={"location": "https://elsewhere.invalid"})

    transport = httpx.MockTransport(respond)
    assert cloud_login.exchange(ORIGIN, A, bind=True, transport=transport) == 307
    with pytest.raises(ValueError):
        cloud_login.exchange("http://ep.example.org", A, bind=True, transport=transport)
