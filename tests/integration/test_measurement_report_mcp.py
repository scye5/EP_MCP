"""Test the unified report at the MCP authentication and result-resource boundary."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from mcp import McpError
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl, SecretStr

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AUTH_PATH, CANDIDATES_PATH, ORIGIN, LiveEPProvider
from ep_mcp.config import ServerConfig
from ep_mcp.models.ep_api import CandidateQuery
from ep_mcp.models.measurement_report import EPMeasurementValidationReport
from ep_mcp.server import open_server

TOKEN = "synthetic-tdic-report-authentication"
START = datetime(2000, 1, 1, tzinfo=UTC)
CONFIG = ServerConfig(
    ep_mode="live",
    archive_mode="offline",
    ep_query=CandidateQuery(start=START, end=START + timedelta(days=1)),
)
AUTH = {
    "authenticated": True,
    "user": {
        "id": 7,
        "email": "private-synthetic@example.invalid",
        "permissions": ["WXT_ACCESS"],
    },
}
ROW = {
    "id": 101,
    "obs_id": "02000000001",
    "detnam": "CMOS01",
    "version": "v1",
    "instrument": "WXT",
    "obs_time": "2000-01-01T00:00:02",
    "ra": 0,
    "dec": 0,
    "pos_err": 200,
    "image_url": ORIGIN
    + "/ep/data_center/obsevation_data/quick_look/image/02000000001/CMOS01/v1",
}


def _provider(monkeypatch, handle):
    def make_live(resolver, query, token, *, policy, expires_at):
        return LiveEPProvider(
            resolver,
            query,
            token,
            policy=HttpPolicy(interval_seconds=0, retries=0),
            transport=httpx.MockTransport(handle),
            expires_at=expires_at,
        )

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", make_live)


async def _report(client, candidate_id="101"):
    reply = await client.call_tool(
        "validate_ep_measurements", {"candidate_id": candidate_id}
    )
    assert not reply.isError and reply.structuredContent["status"] == "partial"
    uri = AnyUrl(reply.structuredContent["details"]["uri"])
    (resource,) = (await client.read_resource(uri)).contents
    report = EPMeasurementValidationReport.model_validate_json(resource.text)
    if report.candidate_source == "missing":
        assert any("No candidate record" in w for w in reply.structuredContent["warnings"])
    assert report.canonical_json() == resource.text
    assert report.sha256() == reply.structuredContent["result"]["report_sha256"]
    assert TOKEN not in resource.text and AUTH["user"]["email"] not in resource.text
    return report, uri


def test_authorized_report_is_reproducible_and_its_resource_is_protected(monkeypatch):
    revoked = False
    seen = []

    def handle(request):
        assert request.headers.get("tdic-token") == TOKEN
        seen.append(request.url.path)
        if request.url.path == AUTH_PATH:
            return httpx.Response(401) if revoked else httpx.Response(200, json=AUTH)
        assert request.url.path == CANDIDATES_PATH
        return httpx.Response(200, json=[ROW])

    _provider(monkeypatch, handle)

    async def run():
        nonlocal revoked
        async with (
            open_server(CONFIG, credential=EPCredential(SecretStr(TOKEN))) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            report, uri = await _report(client)
            again, _ = await _report(client)
            assert report.sha256() == again.sha256()
            assert report.capabilities.live_candidate_metadata == "available"
            assert report.candidate_source == "live"
            assert report.metadata.provenance.api.response_sha256
            assert report.findings["live_candidate_metadata"].status == "validated"
            assert report.findings["references.image_url"].status == "validated"
            assert report.findings["availability.image_url"].status == "skipped"
            assert report.findings["numerical_localization"].status == "skipped"
            missing, _ = await _report(client, "102")
            assert missing.candidate_source == "missing"
            assert missing.findings["candidate_record"].status == "unresolved"
            assert missing.findings["live_candidate_metadata"].status == "validated"
            revoked = True
            with pytest.raises(McpError, match="unavailable"):
                await client.read_resource(uri)
            fallback, _ = await _report(client)
            assert fallback.candidate_source == "missing"
            assert fallback.capabilities.live_candidate_metadata == "revoked"
            assert fallback.findings["live_candidate_metadata"].status == "inaccessible"
            assert fallback.findings["metadata_fields"].status == "skipped"
            assert fallback.metadata is fallback.cross_product is None

    asyncio.run(run())
    assert seen == [AUTH_PATH, CANDIDATES_PATH] + [AUTH_PATH] * 10


def test_live_without_credentials_returns_a_partial_report(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("A credential-free report must never start a live provider")

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", unexpected)

    async def run():
        async with (
            open_server(CONFIG) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            report, _ = await _report(client)
            assert report.candidate_id == "101"
            assert report.candidate_source == "missing"
            assert report.capabilities.live_candidate_metadata == "missing_credential"
            assert report.findings["live_candidate_metadata"].status == "skipped"
            assert report.findings["live_candidate_metadata"].requires == "tdic_token"
            assert report.outcome == "partial"

    asyncio.run(run())
