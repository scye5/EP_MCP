"""Synthetic contract tests for the authenticated TDIC client."""

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl, SecretStr, ValidationError

from ep_mcp.adapters.ep import (
    AmbiguousCandidateID,
    EPProvider,
    FixtureEPProvider,
    InvalidCandidateID,
)
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import (
    AUTH_PATH,
    CANDIDATES_PATH,
    ORIGIN,
    PRODUCTS_PATH,
    VERSIONS_PATH,
    LiveEPError,
    LiveEPProvider,
)
from ep_mcp.config import parse_config
from ep_mcp.models.archive import Cone, EquatorialPosition
from ep_mcp.models.ep_api import CandidateQuery, LightCurveQuery
from ep_mcp.models.observation import Observation
from ep_mcp.services.assessment import CandidateDossier
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.server import open_server

ROOT = Path(__file__).resolve().parents[2]
START = datetime(1999, 12, 31, 23, tzinfo=UTC)
END = datetime(2000, 1, 1, 1, tzinfo=UTC)
QUERY = CandidateQuery(start=START, end=END)
OBS_ID = "02000000001"
TOKEN = "synthetic-tdic-secret"
AUTH = {"authenticated": True, "user": {"id": 1, "permissions": ["WXT_ACCESS"]}}
ROW = {
    "id": 101,
    "source_id": 23,
    "obs_id": OBS_ID,
    "detnam": "CMOS01",
    "version": "01",
    "instrument": "WXT",
    "ra": 2,
    "dec": -4,
    "pos_err": 90,
    "flux": "1e+20",
    "frac_flux": 100,
    "ratio_flux": -2,
    "obs_time": "2000-01-01T00:00:00",
    "exp_time": 0,
    "lc_url": "/synthetic-lc",
    "light_curve_url": "/synthetic-other-lc",
    "extra_native": {"synthetic": True},
}
PRODUCT_QUERY = LightCurveQuery(
    instrument="WXT",
    obs_id=OBS_ID,
    detnam="CMOS01",
    version="01",
    page_size=1,
)
PRODUCT_PATH = PRODUCTS_PATH.format(instrument="WXT", obs_id=OBS_ID)


def resolver():
    return MetadataResolver(ROOT / "config/scientific_defaults.yaml")


def provider(handler, *, query=QUERY, retry=0, timeout=2):
    return LiveEPProvider(
        resolver(),
        query,
        SecretStr(TOKEN),
        policy=HttpPolicy(
            interval_seconds=0,
            retries=retry,
            backoff_seconds=0.001,
            total_seconds=timeout,
        ),
        transport=httpx.MockTransport(handler),
        synthetic=True,
    )


def candidates(rows):
    def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        assert request.url.path == CANDIDATES_PATH
        return httpx.Response(200, json=rows)

    return handle


def test_snapshot_normalizes_through_provider_interface():
    observed = []
    query = CandidateQuery(
        start=START.astimezone(timezone(timedelta(hours=8))),
        end=END.astimezone(timezone(timedelta(hours=8))),
        cone=Cone(
            center=EquatorialPosition(ra_deg=2, dec_deg=-4, frame="FK5_J2000"),
            radius=60,
            unit="arcmin",
        ),
    )

    def handle(request):
        assert request.url.host == "ep.bao.ac.cn" and request.url.scheme == "https"
        assert request.method == "GET" and request.headers["tdic-token"] == TOKEN
        assert (
            "cookie" not in request.headers and "authorization" not in request.headers
        )
        observed.append(request)
        if request.url.path == AUTH_PATH:
            return httpx.Response(
                200,
                json=AUTH,
                headers={"Set-Cookie": "ep-tdic-session=should-not-be-used; Path=/"},
            )
        assert dict(request.url.params) == {
            "start_time": "1999-12-31T23:00:00",
            "end_time": "2000-01-01T01:00:00",
            "ra": "2.0",
            "dec": "-4.0",
            "radius": "1.0",
        }
        return httpx.Response(200, json=[ROW])

    async def run():
        async with provider(handle, query=query) as live:
            ep: EPProvider = live
            (row,) = ep.list_candidates()
            fixed = next(FixtureEPProvider(resolver()).list_candidates())
            assert row.identity.id == "101" and row.identity.obs_id == OBS_ID
            assert (
                row.localization.radius_arcsec.value
                == fixed.localization.radius_arcsec.value
                == 90
            )
            assert row.timing == fixed.timing and row.photometry == fixed.photometry
            assert row.activity == fixed.activity
            assert row.metadata["native_pos_err_unit"].status == "confirmed"
            assert row.metadata["native_pos_err_unit"].value == "arcsec"
            for key in ("pos_err_containment_probability", "flux_energy_band_kev"):
                assert (
                    row.metadata[key] == fixed.metadata[key]
                    and row.metadata[key].status == "inferred"
                )
            for key in (
                "flux_statistic",
                "flux_absorption",
                "candidate_id_persistence",
                "numerical_light_curve_access",
            ):
                assert (
                    row.metadata[key].value is None
                    and row.metadata[key].status == "unknown"
                )
            assert row.provenance.payload == ROW
            assert (
                row.provenance.context.synthetic
                and row.provenance.context.release == "unreported"
            )
            assert row.provenance.api.field_locator == "/0"
            assert row.provenance.api.source_url.startswith(
                ORIGIN + CANDIDATES_PATH + "?"
            )
            assert (
                row.provenance.api.revision == "01"
                and row.provenance.api.release is None
            )
            assert (
                row.provenance.api.request_sha256 and row.provenance.api.response_sha256
            )
            assert row.products.lc_url.url == "/synthetic-lc"
            assert row.products.light_curve_url.url == "/synthetic-other-lc"
            assert TOKEN not in row.model_dump_json()
            assert ep.get_candidate("101") == Observation.model_validate_json(
                row.model_dump_json()
            )
            row.identity.id = "999"
            assert ep.get_candidate("101") is not None
            assert ep.get_candidate("999") is None
            with pytest.raises(InvalidCandidateID, match="decimal SO"):
                ep.get_candidate("SIM-001")
        with pytest.raises(RuntimeError, match="provider context"):
            live.list_candidates()

    asyncio.run(run())
    assert [req.url.path for req in observed] == [AUTH_PATH, CANDIDATES_PATH]


def test_empty_and_missing_fields_and_ambiguous_rows():
    async def run():
        async with provider(candidates([])) as ep:
            assert list(ep.list_candidates()) == [] and ep.get_candidate("101") is None
        rows = [
            {},
            {"id": 101},
            {"id": 101, "instrument": "SY01", "pos_err": 45},
            {
                "id": 100,
                "ra": 361,
                "dec": -90,
                "obs_id": 12,
                "source_id": True,
                "obs_time": START.isoformat(),
                "flux": "broken",
                "frac_flux": -1,
            },
        ]
        async with provider(candidates(rows)) as ep:
            missing, minimal, sy01, bad = ep.list_candidates()
            assert missing.identity.id is None and missing.provenance.quarantined
            assert missing.provenance.payload == {}
            assert minimal.identity.id == "101" and not minimal.provenance.quarantined
            assert minimal.timing.obs_time is None and minimal.photometry.flux is None
            assert sy01.localization.radius_arcsec.value == 45
            assert sy01.metadata["flux_energy_band_kev"].status == "unknown"
            assert sy01.metadata["pos_err_containment_probability"].value is None
            assert bad.provenance.payload == rows[-1]
            assert bad.provenance.quarantined and bad.localization.ra is None
            assert {
                "localization.ra",
                "identity.obs_id",
                "identity.source_id",
                "timing.obs_time",
                "photometry.flux",
                "activity.frac_flux",
            } <= bad.provenance.issues.keys()
            with pytest.raises(AmbiguousCandidateID):
                ep.get_candidate("101")

    asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "data", "kind"),
    [
        (401, b"", "authentication"),
        (403, b"<html>private account data</html>", "forbidden"),
        (302, b"", "authentication"),
        (200, b'{"authenticated":false}', "authentication"),
        (200, b'{"error":"private account data"}', "authentication"),
        (200, b'{"authenticated":true,"user":[]}', "invalid_response"),
        (200, b"<html>login</html>", "invalid_response"),
    ],
)
def test_auth_failure_stops_before_candidate_request(status, data, kind):
    calls = []

    def handle(request):
        calls.append(request.url.path)
        return httpx.Response(
            status, content=data, headers={"Location": "https://invalid.example/"}
        )

    async def run():
        with pytest.raises(LiveEPError) as err:
            async with provider(handle):
                pytest.fail("the authentication response was accepted")
        assert err.value.kind == kind and "private" not in str(err.value)

    asyncio.run(run())
    assert calls == [AUTH_PATH]


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (b'{"error":"sensitive rejection"}', "rejected"),
        (b'{"data":[],"next_cursor":"opaque"}', "invalid_response"),
        (b'["row"]', "invalid_response"),
        (b'[{"id":1,"ra":NaN}]', "invalid_response"),
        (b'[{"id":1,"ra":1e999}]', "invalid_response"),
        (b"{", "invalid_response"),
    ],
)
def test_candidate_response_errors(response, kind):
    def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        return httpx.Response(200, content=response)

    async def run():
        with pytest.raises(LiveEPError) as err:
            async with provider(handle):
                pytest.fail("the broken candidate response was accepted")
        assert err.value.kind == kind and "sensitive" not in str(err.value)

    asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "retry_after", "kind", "attempts"),
    [
        (429, "0", None, 2),
        (429, "3600", "rate_limit", 1),
        (503, None, None, 2),
        (400, None, "http", 1),
    ],
)
def test_bounded_retries(status, retry_after, kind, attempts):
    candidate_calls = []

    def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        candidate_calls.append(request.url.path)
        if len(candidate_calls) == 1:
            headers = {"Retry-After": retry_after} if retry_after is not None else {}
            return httpx.Response(status, headers=headers)
        return httpx.Response(200, json=[])

    async def query():
        async with provider(handle, retry=1) as ep:
            assert not list(ep.list_candidates())

    if kind:
        with pytest.raises(LiveEPError) as err:
            asyncio.run(query())
        assert err.value.kind == kind
    else:
        asyncio.run(query())
    assert len(candidate_calls) == attempts


def test_request_timeout():
    async def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        await asyncio.sleep(1)
        return httpx.Response(200, json=[])

    async def run():
        with pytest.raises(LiveEPError) as err:
            async with provider(handle, timeout=0.01):
                pytest.fail("the deadline was ignored")
        assert err.value.kind == "timeout" and err.value.retryable

    asyncio.run(run())


def product_page(cursor=None, **changes):
    payload = {
        "product_id": "synthetic-id",
        "content_url": "/ep/api/science/products/synthetic-id/content",
        "obs_id": OBS_ID,
        "instrument": "WXT",
        "detnam": "CMOS01",
        "version": "01",
        "archive_version": "3bc",
        "level": 3,
        "product_type": "LC",
        "filename": "synthetic.lc",
        "mime_type": "application/fits",
        "size_bytes": 100,
        "checksum": None,
        "extra": {"synthetic": True},
    }
    return {
        "items": [{**payload, **changes}],
        "page": {
            "returned_count": 1,
            "has_more": cursor is not None,
            "next_cursor": cursor,
        },
        "result_complete": cursor is None,
        "access_scope": "authorized",
    }


def test_metadata_versions_and_paginated_light_curves():
    requests = []

    def handle(request):
        path = request.url.path
        requests.append(path)
        if path == VERSIONS_PATH:
            assert dict(request.url.params) == {"obs_id": OBS_ID, "detnam": "1"}
            return httpx.Response(
                200,
                json={
                    "latest_version": "01",
                    "all_versions": {"01": "/synthetic-version"},
                },
            )
        if path == PRODUCT_PATH:
            params = dict(request.url.params)
            cursor = params.pop("cursor", None)
            assert params == {
                "level": "3",
                "detnam": "CMOS01",
                "version": "01",
                "product_type": "LC",
                "page_size": "1",
            }
            if cursor:
                assert cursor == "opaque-page-2"
                return httpx.Response(200, json=product_page(filename="synthetic-2.lc"))
            return httpx.Response(200, json=product_page("opaque-page-2"))
        return candidates([ROW])(request)

    async def run():
        async with provider(handle) as ep:
            versions = await ep.get_observation_versions(OBS_ID, "1")
            assert (
                versions.metadata.latest_version == "01"
                and versions.provenance.record_id == OBS_ID
            )
            with pytest.raises(ValueError, match="current candidate snapshot"):
                await ep.get_observation_versions("99999999999", "CMOS01")
            first = await ep.list_light_curve_products(PRODUCT_QUERY)
            assert not first.metadata.result_complete and first.metadata.page.has_more
            second = await ep.list_light_curve_products(
                PRODUCT_QUERY.model_copy(
                    update={"cursor": first.metadata.page.next_cursor}
                )
            )
            assert second.metadata.result_complete and not second.metadata.page.has_more
            assert second.metadata.items[0].filename == "synthetic-2.lc"
            assert first.metadata.items[0].archive_version == "3bc"
            assert second.metadata.items[0].model_extra == {
                "extra": {"synthetic": True}
            }
            assert "opaque-page-2" not in second.provenance.model_dump_json()

    asyncio.run(run())
    assert requests == [
        AUTH_PATH,
        CANDIDATES_PATH,
        VERSIONS_PATH,
        PRODUCT_PATH,
        PRODUCT_PATH,
    ]


@pytest.mark.parametrize(
    "status, body, kind",
    [
        (409, {}, "stale"),
        (404, {}, "not_found"),
        (200, product_page("same-cursor"), "invalid_response"),
        (200, product_page(obs_id="99999999999"), "invalid_response"),
        (
            200,
            {**product_page("another-cursor"), "result_complete": True},
            "invalid_response",
        ),
    ],
)
def test_product_page_failures(status, body, kind):
    def handle(request):
        if request.url.path == PRODUCT_PATH:
            return httpx.Response(status, json=body)
        return candidates([ROW])(request)

    async def run():
        async with provider(handle) as ep:
            with pytest.raises(LiveEPError) as err:
                await ep.list_light_curve_products(
                    PRODUCT_QUERY.model_copy(update={"cursor": "same-cursor"})
                )
            assert err.value.kind == kind

    asyncio.run(run())


@pytest.mark.parametrize(
    "start, end",
    [
        (START, START),
        (START, datetime(2000, 1, 5, tzinfo=UTC)),
        (START.replace(microsecond=1), END),
        (START.replace(tzinfo=None), END),
    ],
)
def test_rejects_invalid_candidate_windows(start, end):
    with pytest.raises(ValidationError):
        CandidateQuery(start=start, end=end)


def test_no_token_and_no_raw_product_selectors():
    with pytest.raises(LiveEPError, match="EP_TDIC_TOKEN"):
        LiveEPProvider(resolver(), QUERY, SecretStr(""))
    for fields in (
        {"product_type": "EVT"},
        {"instrument": "FXT"},
        {"obs_id": "../private"},
        {"detnam": "1"},
    ):
        with pytest.raises(ValidationError):
            LightCurveQuery.model_validate({**PRODUCT_QUERY.model_dump(), **fields})


def test_operations_are_pinned_and_quick_tool_is_unpaginated():
    snapshot = (ROOT / "contracts/ep-openapi.json").read_bytes()
    assert (
        hashlib.sha256(snapshot).hexdigest()
        == "06d9d7ed43f6666aa673599d74ac26c2cce50fbf7dc6b9a93d4593ab9096ee8b"
    )
    contract = json.loads(snapshot)
    for path, operation_id in {
        AUTH_PATH: "notebook_check_auth",
        CANDIDATES_PATH: "notebook_wxt_so_by_time",
        VERSIONS_PATH: "api_bp_obsevation_data_wxt_observation_detail__get",
        PRODUCTS_PATH: "science_mcp_observations__instrument___obs_id__products_get",
    }.items():
        assert contract["paths"][path]["get"]["operationId"] == operation_id
    params = {
        param["name"]
        for param in contract["paths"][CANDIDATES_PATH]["get"]["parameters"]
    }
    assert params == {"start_time", "end_time", "ra", "dec", "radius"}
    assert contract["components"]["securitySchemes"]["tdic-token"]["in"] == "header"


def test_live_snapshot_through_mcp_pagination_and_lookup(monkeypatch):
    monkeypatch.setenv("EP_TDIC_TOKEN", TOKEN)
    monkeypatch.delenv("EP_ARCHIVE_MODE", raising=False)
    seen = []
    handle = candidates([ROW, {**ROW, "id": 102}])

    def mock(request):
        seen.append(request.url.path)
        return handle(request)

    def make_live(resolver, query, token, *, policy):
        assert token.get_secret_value() == TOKEN
        return provider(mock, query=query)

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", make_live)
    config = parse_config(
        [
            "--ep-mode",
            "live",
            "--ep-start-time",
            START.isoformat(),
            "--ep-end-time",
            END.isoformat(),
        ]
    )
    assert config.archive_mode == "offline"

    async def run():
        async with (
            open_server(parse_config(["--ep-mode", "fixture"])) as fixture_server,
            create_connected_server_and_client_session(
                fixture_server
            ) as fixture_client,
        ):
            fixture_tool = next(
                tool
                for tool in (await fixture_client.list_tools()).tools
                if tool.name == "vet_ep_candidate"
            )
            fixture_reply = await fixture_client.call_tool(
                "vet_ep_candidate", {"candidate_id": "SIM-001"}
            )
            (fixture_resource,) = (
                await fixture_client.read_resource(
                    AnyUrl(fixture_reply.structuredContent["details"]["uri"])
                )
            ).contents
            fixture_dossier = CandidateDossier.model_validate_json(
                fixture_resource.text
            )
        async with (
            open_server(config) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            first = await client.call_tool("list_ep_candidates", {"limit": 1})
            body = first.structuredContent
            assert body["ep_mode"] == "live" and body["synthetic"]
            assert body["result"]["items"][0]["identity"]["id"] == "101"
            second = await client.call_tool(
                "list_ep_candidates",
                {"limit": 1, "cursor": body["result"]["next_cursor"]},
            )
            assert (
                second.structuredContent["result"]["items"][0]["identity"]["id"]
                == "102"
            )
            assert second.structuredContent["result"]["next_cursor"] is None
            detail = await client.call_tool("get_ep_candidate", {"candidate_id": "101"})
            assert (
                detail.structuredContent["result"]["provenance"]["api"]["field_locator"]
                == "/0"
            )
            invalid = await client.call_tool(
                "get_ep_candidate", {"candidate_id": "SIM-001"}
            )
            assert (
                invalid.isError
                and "decimal SO" in invalid.structuredContent["warnings"][0]
            )
            absent = await client.call_tool("get_ep_candidate", {"candidate_id": "99"})
            assert not absent.isError and absent.structuredContent["status"] == "empty"
            live_tool = next(
                tool
                for tool in (await client.list_tools()).tools
                if tool.name == "vet_ep_candidate"
            )
            assert live_tool.inputSchema == fixture_tool.inputSchema
            assert live_tool.outputSchema == fixture_tool.outputSchema
            live_reply = await client.call_tool(
                "vet_ep_candidate", {"candidate_id": "101"}
            )
            assert not live_reply.isError
            validator = Draft202012Validator(live_tool.outputSchema)
            validator.validate(fixture_reply.structuredContent)
            validator.validate(live_reply.structuredContent)
            assert live_reply.structuredContent["status"] == "unavailable"
            (live_resource,) = (
                await client.read_resource(
                    AnyUrl(live_reply.structuredContent["details"]["uri"])
                )
            ).contents
            live_dossier = CandidateDossier.model_validate_json(live_resource.text)
            assert (
                fixture_dossier.workflow_version
                == live_dossier.workflow_version
                == "ep-investigation-v1"
            )
            assert live_dossier.association.observation.provenance.api is not None
            assert (
                fixture_dossier.model_dump().keys() == live_dossier.model_dump().keys()
            )

    asyncio.run(run())
    assert seen == [AUTH_PATH, CANDIDATES_PATH]
