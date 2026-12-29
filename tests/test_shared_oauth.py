import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from starlette.testclient import TestClient
from ep_mcp import private_http, shared_oauth
from ep_mcp.config import ServerConfig
from ep_mcp.http_transport import create_http_app
from ep_mcp.tools.runtime import SessionRuntime

origin = "https://59.110.221.97:30765"
resource = origin + "/mcp/tdic"
redirect = "http://127.0.0.1:37787/callback"
secret = secrets.token_urlsafe(32)


async def verify_test(credential):
    assert credential.token.get_secret_value() == secret
    return private_http.VerifiedTDIC(712211, ("WXT_ACCESS",))


def register(c):
    r = c.post(
        "/oauth/register",
        json={
            "redirect_uris": [redirect],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": "tdic",
        },
    )
    assert r.status_code == 201, (r.status_code, r.text)
    return r.json()["client_id"]


def exchange(c, client, resource=resource):
    v = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest())
        .decode()
        .rstrip("=")
    )
    r = c.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client,
            "redirect_uri": redirect,
            "state": "check-state",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": resource,
            "scope": "tdic",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302, (r.status_code, r.text)
    consent = r.headers["location"]
    assert c.get(consent).status_code == 200
    accepted = c.post(
        consent,
        headers={"Origin": origin, "Content-Type": "application/octet-stream"},
        content=secret,
    )
    assert accepted.status_code == 200, accepted.status_code
    callback = parse_qs(urlsplit(accepted.json()["redirect_uri"]).query)
    assert callback["state"] == ["check-state"]
    form = {
        "client_id": client,
        "grant_type": "authorization_code",
        "code": callback["code"][0],
        "redirect_uri": redirect,
        "code_verifier": v,
        "resource": resource,
    }
    r = c.post("/oauth/token", data=form)
    assert r.status_code == 200, (r.status_code, r.text)
    assert c.post("/oauth/token", data=form).status_code == 400
    return r.json()


def rpc(c, path, method, key=None, sid=None, params=None):
    heads = {"Accept": "application/json, text/event-stream"}
    if key:
        heads["Authorization"] = "Bearer " + key
    if sid:
        heads.update({"Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18"})
    msg = {"jsonrpc": "2.0", "method": method}
    if not method.startswith("notifications/"):
        msg["id"] = 1
    if params is not None:
        msg["params"] = params
    return c.post(path, headers=heads, json=msg)


def init(c, path, key=None):
    r = rpc(
        c,
        path,
        "initialize",
        key,
        params={
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "oauth-contract-test", "version": "1"},
        },
    )
    assert r.status_code == 200 and "result" in r.json(), r.status_code
    sid = r.headers["mcp-session-id"]
    assert rpc(c, path, "notifications/initialized", key, sid).status_code == 202
    return sid


def runtime_state(c, path, sid, key=None):
    r = rpc(
        c, path, "tools/call", key, sid, {"name": "get_runtime_config", "arguments": {}}
    )
    assert r.status_code == 200, r.status_code
    assert "www-authenticate" not in r.headers
    return r.json()["result"]["structuredContent"]


async def fixture_permissions(runtime):
    if runtime.credential is None:
        return "missing_credential", frozenset()
    return "available", runtime.credential.binding_permissions


def test_shared_oauth_and_legacy_bearer(tmp_path):
    cfg = ServerConfig(
        transport="streamable-http",
        http_allow_live_ep=True,
        http_self_service=True,
        http_oauth=True,
        http_trusted_proxy_origins=(origin,),
        http_audit_dir=tmp_path,
    )
    with (
        patch.object(shared_oauth, "verify", verify_test),
        patch.object(private_http, "verify", verify_test),
        patch.object(shared_oauth, "ACCESS_SECONDS", 20),
        patch.object(SessionRuntime, "_permissions", fixture_permissions),
    ):
        with TestClient(
            create_http_app(cfg), base_url=origin, client=("127.0.0.1", 41000)
        ) as c:
            hello = rpc(c, "/mcp/tdic", "tools/list")
            assert (
                hello.status_code == 401
                and "resource_metadata" in hello.headers["www-authenticate"]
            )
            metadata = c.get("/.well-known/oauth-protected-resource/mcp/tdic")
            assert metadata.json()["resource"] == resource
            assert (
                c.get("/.well-known/oauth-authorization-server/oauth")
                .json()["token_endpoint"]
                .endswith("/oauth/token")
            )
            assert c.get("/authorize").status_code == 200
            public = init(c, "/mcp")
            public_tools = rpc(c, "/mcp", "tools/list", sid=public).json()["result"][
                "tools"
            ]
            assert not any(
                t["name"] == "list_recent_wxt_detections" for t in public_tools
            )
            assert not any(t["name"] == "authorize_tdic" for t in public_tools)
            anonymous = runtime_state(c, "/mcp", public)
            assert anonymous["ep_mode"] == "offline"
            assert anonymous["tdic_authorization"]["protected_mcp_url"] == resource
            assert anonymous["tdic_authorization"]["mcp_url"] == origin + "/mcp"
            alias = c.get("/.well-known/oauth-protected-resource/mcp")
            assert (
                alias.status_code == 200 and alias.json()["resource"] == origin + "/mcp"
            )
            assert rpc(c, "/mcp", "tools/list", sid=public).status_code == 200
            client_a, client_b = register(c), register(c)
            a, b = exchange(c, client_a, origin + "/mcp"), exchange(c, client_b)
            assert a["access_token"] == b["access_token"]
            access = a["access_token"]
            private = init(c, "/mcp", access)
            for _ in range(2):
                live = runtime_state(c, "/mcp", private, access)
                assert live["ep_mode"] == live["defaults"]["ep_mode"] == "live"
                assert live["window"] is None and live["tdic_status"] == "available"
            assert runtime_state(c, "/mcp", public)["ep_mode"] == "offline"
            assert rpc(c, "/mcp", "tools/list", sid=private).status_code == 404
            sid_a, sid_b = init(c, "/mcp/tdic", access), init(c, "/mcp/tdic", access)
            assert sid_a != sid_b
            assert runtime_state(c, "/mcp/tdic", sid_a, access)["ep_mode"] == "live"

            def close(sid):
                return c.delete(
                    "/mcp/tdic",
                    headers={
                        "Authorization": "Bearer " + access,
                        "Mcp-Session-Id": sid,
                        "MCP-Protocol-Version": "2025-06-18",
                    },
                )

            assert close(sid_a).status_code in (200, 204)
            assert rpc(c, "/mcp/tdic", "tools/list", access, sid_a).status_code == 404
            assert rpc(c, "/mcp/tdic", "tools/list", access, sid_b).status_code == 200
            time.sleep(a["expires_in"] + 1.1)

            def refresh(name, entry, target=resource):
                r = c.post(
                    "/oauth/token",
                    data={
                        "client_id": name,
                        "grant_type": "refresh_token",
                        "refresh_token": entry["refresh_token"],
                        "resource": target,
                    },
                )
                assert r.status_code == 200, (r.status_code, r.text)
                return r.json()

            na, nb = refresh(client_a, a, origin + "/mcp"), refresh(client_b, b)
            new = na["access_token"]
            assert new != access and new == nb["access_token"]
            assert runtime_state(c, "/mcp", private, new)["ep_mode"] == "live"
            assert rpc(c, "/mcp/tdic", "tools/list", access, sid_b).status_code == 401
            assert rpc(c, "/mcp/tdic", "tools/list", new, sid_b).status_code == 200
            assert (
                c.delete(
                    "/tdic-session", headers={"Authorization": "Bearer " + new}
                ).status_code
                == 204
            )
            assert rpc(c, "/mcp/tdic", "tools/list", new, sid_b).status_code == 401
            legacy = c.post(
                "/authorize",
                headers={"Origin": origin, "Content-Type": "application/octet-stream"},
                content=secret,
            )
            assert legacy.status_code == 200
            assert legacy.headers["content-type"].startswith("text/plain")
            legacy_access = legacy.text
            legacy_sid = init(c, "/mcp", legacy_access)
            assert (
                rpc(c, "/mcp", "tools/list", legacy_access, legacy_sid).status_code
                == 200
            )
            assert (
                c.delete(
                    "/tdic-session",
                    headers={"Authorization": "Bearer " + legacy_access},
                ).status_code
                == 204
            )
