"""Optional EP authorization, credential isolation and public fallback tests."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from mcp import McpError
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl, SecretStr

from ep_mcp.adapters.ep_auth import (
    EPCredential,
    InvalidLocalEPSecret,
    take_ep_credential,
)
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AUTH_PATH, CANDIDATES_PATH, ORIGIN, LiveEPProvider
from ep_mcp.config import parse_config
from ep_mcp.models.ep_api import EPCapabilities
from ep_mcp.models.observation import Observation
from ep_mcp.server import open_server
from ep_mcp.services.product_validation import (
    probe_ep_product_availability,
    validate_ep_products,
)

START = datetime(2000, 1, 1, tzinfo=UTC)
END = START + timedelta(days=1)
TOKEN = "synthetic-tdic-credential+one"
AUTH = {
    "authenticated": True,
    "user": {
        "id": 81,
        "email": "synthetic-account@example.invalid",
        "permissions": ["WXT_ACCESS"],
    },
}
PREVIEW = (
    ORIGIN + "/ep/data_center/obsevation_data/quick_look/image/02000000001/CMOS1/v1"
)
ROW = {
    "id": 101,
    "ra": 2,
    "dec": -4,
    "obs_id": "02000000001",
    "detnam": "CMOS1",
    "index_in_det": 3,
    "obs_time": "2000-01-01T00:01:00",
    "version": "v1",
    "instrument": "WXT",
    "image_url": PREVIEW,
}


def config(offline: Path | None = None):
    args = [
        "--ep-mode",
        "live",
        "--archive-mode",
        "offline",
        "--ep-start-time",
        START.isoformat(),
        "--ep-end-time",
        END.isoformat(),
    ]
    if offline is not None:
        args.extend(["--offline-record-path", str(offline)])
    return parse_config(args)


def install_live(monkeypatch, handler, *, now=None):
    def provider(resolver, query, token, *, policy, expires_at):
        return LiveEPProvider(
            resolver,
            query,
            token,
            expires_at=expires_at,
            policy=HttpPolicy(interval_seconds=0, retries=0, total_seconds=1),
            transport=httpx.MockTransport(handler),
            **({"now": now} if now is not None else {}),
        )

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", provider)


async def capabilities(client):
    available = (await client.list_resources()).resources
    (resource,) = [
        entry for entry in available if entry.name == "EP capability availability"
    ]
    (body,) = (await client.read_resource(resource.uri)).contents
    return EPCapabilities.model_validate_json(body.text)


async def available_ids(client):
    response = await client.call_tool("list_ep_candidates", {})
    assert not response.isError
    return [
        row["identity"]["id"] for row in response.structuredContent["result"]["items"]
    ]


def test_default_and_explicit_live_without_injection_are_credential_free(monkeypatch):
    monkeypatch.setenv("EP_TDIC_TOKEN", TOKEN)

    def unused(*args, **kwargs):
        pytest.fail(
            "Embedding a server must never inherit process-global EP credentials"
        )

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", unused)

    async def run():
        async with open_server(parse_config(["--ep-mode", "offline"])) as server:
            async with create_connected_server_and_client_session(server) as client:
                cap = await capabilities(client)
                assert cap.candidate_mode == "offline" and not cap.local_candidate_snapshot
                assert cap.live_candidate_metadata == "disabled"
                assert (
                    cap.local_metadata_validation
                    and cap.anonymous_quick_look_validation
                )
                reply = await client.call_tool("list_ep_candidates", {})
                assert reply.structuredContent["status"] == "unavailable"
                tools = {tool.name for tool in (await client.list_tools()).tools}
        async with open_server(config()) as server:
            async with create_connected_server_and_client_session(server) as client:
                cap = await capabilities(client)
                assert (
                    cap.candidate_mode == "offline" and not cap.local_candidate_snapshot
                )
                assert cap.live_candidate_metadata == "missing_credential"
                reply = await client.call_tool("list_ep_candidates", {})
                assert reply.structuredContent["status"] == "unavailable"
                assert {
                    tool.name for tool in (await client.list_tools()).tools
                } == tools

    asyncio.run(run())


@pytest.mark.parametrize("failure", [401, 403, 200])
def test_authentication_failure_retains_local_metadata_and_public_quicklooks(
    monkeypatch, tmp_path, caplog, failure
):
    export = tmp_path / "synthetic-local.json"
    export.write_text(
        json.dumps(
            {
                "context": {
                    "origin": "synthetic local test",
                    "release": "synthetic",
                    "serializer": "native",
                    "retrieved_at": START.isoformat(),
                    "instrument": "WXT",
                    "synthetic": True,
                },
                "records": [
                    ROW | {"id": "LOCAL-101"},
                    ROW | {"id": "LOCAL-102", quote(TOKEN, safe=""): True},
                ],
            }
        )
    )
    seen = []

    def denied(request):
        seen.append(request.url.path)
        assert request.headers["tdic-token"] == TOKEN
        return httpx.Response(
            failure, json={"error": TOKEN, "internal": "private failure"}
        )

    def anonymous(request):
        assert request.method == "HEAD" and str(request.url) == PREVIEW
        assert (
            "tdic-token" not in request.headers
            and "authorization" not in request.headers
        )
        return httpx.Response(200, headers={"Content-Type": "image/gif"})

    install_live(monkeypatch, denied)

    async def run():
        async with open_server(
            config(export), credential=EPCredential(SecretStr(TOKEN))
        ) as server:
            async with create_connected_server_and_client_session(server) as client:
                cap = await capabilities(client)
                assert cap.live_candidate_metadata == (
                    "denied" if failure == 403 else "authentication_failed"
                )
                assert cap.local_candidate_snapshot and cap.candidate_mode == "offline"
                page = await client.call_tool("list_ep_candidates", {"limit": 1})
                (summary,) = page.structuredContent["result"]["items"]
                assert summary["identity"]["id"] == "LOCAL-101"
                reply = await client.call_tool(
                    "get_ep_candidate", {"candidate_id": "LOCAL-101"}
                )
                assert TOKEN not in reply.model_dump_json()
                assert "private failure" not in reply.model_dump_json()
                row = Observation.model_validate(reply.structuredContent["result"])
                result = await probe_ep_product_availability(
                    validate_ep_products(row), transport=httpx.MockTransport(anonymous)
                )
                assert result.products["image_url"].availability.status == "available"
                for name in ("get_ep_candidate", "validate_ep_measurements"):
                    withheld = await client.call_tool(
                        name, {"candidate_id": "LOCAL-102"}
                    )
                    assert withheld.structuredContent["status"] == "error"
                    assert withheld.structuredContent["details"] is None
                    assert quote(TOKEN, safe="") not in withheld.model_dump_json()

    asyncio.run(run())
    assert seen == [AUTH_PATH] and TOKEN not in caplog.text


def test_separate_live_servers_use_distinct_credentials_and_snapshots(monkeypatch):
    token_b = "synthetic-tdic-credential+two"
    seen = []

    def upstream(request):
        token = request.headers["tdic-token"]
        assert "cookie" not in request.headers
        assert request.url.host == "ep.bao.ac.cn"
        assert token in (TOKEN, token_b)
        seen.append((token, request.url.path))
        candidate = 101 if token == TOKEN else 102
        if request.url.path == AUTH_PATH:
            return httpx.Response(
                200, json=AUTH | {"user": AUTH["user"] | {"id": candidate}}
            )
        assert request.url.path == CANDIDATES_PATH
        return httpx.Response(200, json=[ROW | {"id": candidate}])

    install_live(monkeypatch, upstream)

    async def run():
        async with (
            open_server(config(), credential=EPCredential(SecretStr(TOKEN))) as one,
            open_server(config(), credential=EPCredential(SecretStr(token_b))) as two,
            create_connected_server_and_client_session(one) as client_one,
            create_connected_server_and_client_session(two) as client_two,
        ):
            assert (
                await capabilities(client_one)
            ).live_candidate_metadata == "available"
            assert (
                await capabilities(client_two)
            ).live_candidate_metadata == "available"
            assert await available_ids(client_one) == ["101"]
            assert await available_ids(client_two) == ["102"]
            dossier = await client_one.call_tool(
                "vet_ep_candidate", {"candidate_id": "101"}
            )
            uri = AnyUrl(dossier.structuredContent["details"]["uri"])
            with pytest.raises(McpError, match="unavailable"):
                await client_two.read_resource(uri)
            with pytest.raises(RuntimeError, match="single stdio connection"):
                async with one.lifespan(one):
                    pytest.fail("second connection attached to an authorized snapshot")

    asyncio.run(run())
    assert [token for token, path in seen if path == CANDIDATES_PATH] == [
        TOKEN,
        token_b,
    ]


@pytest.mark.parametrize(
    "reason", ["expired", "legacy", "unauthorized", "identity", "permission"]
)
def test_expiry_and_remote_revocation_discard_cached_results(monkeypatch, reason):
    day = END
    clock = START
    rejected = False
    requests = []

    def upstream(request):
        requests.append(request.url.path)
        if request.url.path == CANDIDATES_PATH:
            return httpx.Response(200, json=[ROW])
        if rejected and reason == "legacy":
            return httpx.Response(200, json={"error": TOKEN})
        if rejected and reason == "unauthorized":
            return httpx.Response(401)
        if rejected and reason == "identity":
            return httpx.Response(200, json=AUTH | {"user": AUTH["user"] | {"id": 82}})
        if rejected and reason == "permission":
            return httpx.Response(
                200, json=AUTH | {"user": AUTH["user"] | {"permissions": []}}
            )
        return httpx.Response(200, json=AUTH)

    install_live(monkeypatch, upstream, now=lambda: clock)

    async def run():
        nonlocal clock, rejected
        async with (
            open_server(
                config(), credential=EPCredential(SecretStr(TOKEN), day)
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            first = await client.call_tool("vet_ep_candidate", {"candidate_id": "101"})
            uri = AnyUrl(first.structuredContent["details"]["uri"])
            assert (await client.read_resource(uri)).contents
            before = len(requests)
            if reason == "expired":
                clock = day
            else:
                rejected = True
            with pytest.raises(McpError, match="unavailable"):
                await client.read_resource(uri)
            # A definitive loss persists even if upstream would accept the credential again.
            rejected = False
            cap = await capabilities(client)
            assert cap.live_candidate_metadata == (
                "expired" if reason == "expired" else "revoked"
            )
            assert await available_ids(client) == []
            assert len(requests) == before + (reason != "expired")
            public = await client.call_tool(
                "search_xray_counterparts",
                {
                    "position": {"ra_deg": 2, "dec_deg": -4, "frame": "FK5_J2000"},
                    "radius_arcsec": 90,
                },
            )
            assert not public.isError

    asyncio.run(run())


def test_expired_at_start_and_credential_arguments_never_reach_upstream(monkeypatch):
    def unused(request):
        pytest.fail(
            "expired token or credential-bearing tool argument reached the network"
        )

    install_live(monkeypatch, unused, now=lambda: START)

    async def run():
        async with (
            open_server(
                config(), credential=EPCredential(SecretStr(TOKEN), START)
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            assert (await capabilities(client)).live_candidate_metadata == "expired"
            for args in (
                {"candidate_id": "101", "api_key": "other-secret"},
                {"candidate_id": TOKEN},
                {"candidate_id": quote(TOKEN, safe="")},
                {
                    "observation": {
                        "provenance": {"payload": {"tdic-token": "other-secret"}}
                    }
                },
                {"observation": {"provenance": {"payload": {TOKEN: None}}}},
            ):
                reply = await client.call_tool("vet_ep_candidate", args)
                assert reply.structuredContent["status"] == "invalid_input"
                assert TOKEN not in reply.model_dump_json()
                assert "other-secret" not in reply.model_dump_json()
                assert reply.structuredContent["warnings"] == [
                    "Credentials are not tool inputs."
                ]

    asyncio.run(run())


def test_process_secret_is_consumed_and_invalid_expiry_is_safe(monkeypatch):
    monkeypatch.setenv("EP_TDIC_TOKEN", TOKEN)
    monkeypatch.setenv("EP_TDIC_TOKEN_EXPIRES_AT", END.isoformat())
    bound = take_ep_credential()
    assert bound.token.get_secret_value() == TOKEN and bound.expires_at == END
    assert TOKEN not in repr(bound) and take_ep_credential() is None
    monkeypatch.setenv("EP_TDIC_TOKEN", TOKEN)
    monkeypatch.setenv("EP_TDIC_TOKEN_EXPIRES_AT", "invalid-" + TOKEN)
    with pytest.raises(InvalidLocalEPSecret) as error:
        take_ep_credential()
    assert TOKEN not in str(error.value)
    assert take_ep_credential() is None


def test_transient_auth_check_failure_does_not_publish_private_results(monkeypatch):
    reachable = True

    def upstream(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH) if reachable else httpx.Response(503)
        return httpx.Response(200, json=[ROW])

    install_live(monkeypatch, upstream)

    async def run():
        nonlocal reachable
        async with (
            open_server(config(), credential=EPCredential(SecretStr(TOKEN))) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            assert await available_ids(client) == ["101"]
            reachable = False
            assert await available_ids(client) == []
            cap = await capabilities(client)
            assert cap.live_candidate_metadata == "unavailable"
            assert cap.local_metadata_validation and cap.anonymous_quick_look_validation
            reachable = True
            assert await available_ids(client) == ["101"]

    asyncio.run(run())


def test_authorization_loss_during_investigation_withholds_the_dossier(monkeypatch):
    checks = 0

    def upstream(request):
        nonlocal checks
        if request.url.path == CANDIDATES_PATH:
            return httpx.Response(200, json=[ROW])
        checks += 1
        return httpx.Response(200, json=AUTH) if checks <= 2 else httpx.Response(401)

    install_live(monkeypatch, upstream)

    async def run():
        async with (
            open_server(config(), credential=EPCredential(SecretStr(TOKEN))) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await client.call_tool("vet_ep_candidate", {"candidate_id": "101"})
            assert reply.structuredContent["ep_mode"] == "offline"
            assert reply.structuredContent["details"] is None
            assert (await capabilities(client)).live_candidate_metadata == "revoked"
            assert checks == 3

    asyncio.run(run())
