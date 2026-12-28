import asyncio
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, McpError, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl, SecretStr

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.ep_coverage import OfflineEPCoverageProvider
from ep_mcp.adapters.ep_observations import (
    LiveFXTObservationProvider,
    LiveWXTNavigationProvider,
    OfflineEPObservationProvider,
)
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AUTH_PATH, VERSIONS_PATH
from ep_mcp.config import ConfigurationError, ServerConfig, parse_config
from ep_mcp.models.ep_observations import FXTSearchQuery, ObservationDetailQuery
from ep_mcp.server import open_server
from ep_mcp.services.ep_observations import FXT_POSITION_PATH, FXT_SOURCE_PATH
from ep_mcp.tools.registration import Publication

TOKEN = "synthetic-fxt-secret"
OBS_ID = "00000000001"
POSITION = {"ra_deg": 2, "dec_deg": -4, "frame": "FK5_J2000"}
WINDOW = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:10:00Z"}
SOURCE = 81
SOURCE_PATH = FXT_SOURCE_PATH.format(source_id=SOURCE)
POLICY = HttpPolicy(interval_seconds=0, retries=0)


def auth(*roles):
    return httpx.Response(
        200,
        json={
            "authenticated": True,
            "user": {"id": 1, "email": "user@example.invalid", "permissions": roles},
        },
    )


def notebook(match, rows, *, truncated=False):
    total_obs = len({row["obs_id"] for row in rows})
    data = {
        "instrument": "fxt",
        "match_type": match,
        "items": rows,
        "count": len(rows),
        "total": len(rows) + int(truncated),
        "observation_count": total_obs,
        "total_observations": total_obs + int(truncated),
        "truncated": truncated,
        "limit": 100,
        "download_authorization": {
            "authorized_count": 1,
            "denied_count": 0,
            "authorized_items": [
                {
                    "obs_id": OBS_ID,
                    "detnam": "FXTA",
                    "download_allowed": True,
                    "download_public": False,
                }
            ],
        },
        "bulk_download_items": [{"script": "ignored"}],
    }
    if match != "position":
        data["source_id"] = SOURCE
    return httpx.Response(200, json={"status": "success", "data": data})


def mock_fxt(monkeypatch, respond):
    def provider(credential, **_):
        return LiveFXTObservationProvider(
            credential, policy=POLICY, transport=httpx.MockTransport(respond)
        )

    monkeypatch.setattr("ep_mcp.server.LiveFXTObservationProvider", provider)


@pytest.fixture
def inspect_synthetic_replies(monkeypatch):
    """Inspect labeled mock results in-process while keeping credential checks active."""
    monkeypatch.setattr(
        Publication, "_withhold_synthetic", staticmethod(lambda reply, details: False)
    )


async def call(client, tool, arguments):
    reply = await client.call_tool(tool, arguments)
    assert reply.structuredContent is not None
    return reply.structuredContent


def test_fxt_only_role_and_time_queries_use_separate_paths(
    monkeypatch, inspect_synthetic_replies
):
    requests = []
    coverage = OfflineEPCoverageProvider(fixture=True)

    # Keep the test coverage data labeled synthetic through the MCP response.
    replay = coverage.query_coverage

    async def replay_coverage(_provider, query):
        return await replay(query)

    monkeypatch.setattr(OfflineEPCoverageProvider, "query_coverage", replay_coverage)

    def respond(request):
        requests.append(request.url.path)
        assert request.headers["tdic-token"] == TOKEN
        assert {"authorization", "cookie"}.isdisjoint(request.headers)
        if request.url.path == AUTH_PATH:
            return auth("FXT_VIEW")
        pointing = {
            "obs_id": OBS_ID,
            "detnam": "FXTA",
            "version": "02",
            "record_id": 131,
            "record_type": "fxt_detection",
            "pnt_ra": 2.2,
            "pnt_dec": -4.1,
            "obs_start": "2026-01-01T00:01:00Z",
            "exp_time": 120,
            "flux": 100,
        }
        if request.url.path == FXT_POSITION_PATH:
            assert dict(request.url.params) == {
                "ra": "2.0",
                "dec": "-4.0",
                "radius_arcsec": "60",
                "limit": "100",
            }
            return notebook("position", [pointing], truncated=True)
        assert request.url.path == SOURCE_PATH
        assert dict(request.url.params) == {"limit": "100"}
        rows = [
            pointing | {"source_id": SOURCE},
            {
                "obs_id": OBS_ID,
                "record_id": 132,
                "source_id": SOURCE,
                "record_type": "fxt_so",
                "flux": 0,
                "flux_unit": "synthetic-unit",
            },
            {
                "obs_id": OBS_ID,
                "record_id": 133,
                "source_id": SOURCE,
                "record_type": "fxt_so",
            },
            {
                "obs_id": OBS_ID,
                "record_id": 134,
                "source_id": SOURCE,
                "record_type": "unverified",
                "flux": 9,
            },
        ]
        return notebook("source_or_target", rows)

    mock_fxt(monkeypatch, respond)

    async def run():
        async with (
            open_server(
                parse_config(["--ep-observation-mode", "live"]),
                credential=EPCredential(SecretStr(TOKEN)),
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            position = await call(
                client, "search_fxt_observations", {"position": POSITION}
            )
            assert position["status"] == "partial" and position["synthetic"]
            result = position["result"]
            assert result["access_scope"] == "authorized"
            assert result["submitted_position"] == POSITION
            rows = result["observations"]
            assert rows["truncated"] and rows["next_cursor"] is None
            assert rows["observation_count"] == 1 and rows["total_observations"] == 2
            assert (
                rows["pointings"][0]["obs_id"] == OBS_ID
                and rows["pointings"][0]["pnt_ra"] == 2.2
            )
            assert (
                "flux" not in rows["pointings"][0] and not rows["source_measurements"]
            )
            assert not rows["download_authorization"]["authorized_items"][0][
                "download_public"
            ]

            source = await call(
                client, "search_fxt_observations", {"source_id": SOURCE}
            )
            rows = source["result"]["observations"]
            assert rows["count"] == 4 and rows["observation_count"] == 1
            assert [row["record_id"] for row in rows["pointings"]] == [131]
            assert [row["record_id"] for row in rows["source_measurements"]] == [
                132,
                133,
            ]
            assert rows["source_measurements"][0]["flux"] == {
                "native_value": 0,
                "native_unit": "synthetic-unit",
                "metadata_status": "unverified",
            }
            assert rows["source_measurements"][1]["flux"] is None
            assert "flux" not in rows["unclassified_records"][0]
            assert TOKEN not in str(source) and "user@example.invalid" not in str(
                source
            )

            coverage_args = {
                "position": POSITION | {"frame": "ICRS"},
                "window": WINDOW,
                "page_size": 1,
            }
            first = await call(client, "search_fxt_observations", coverage_args)
            assert (
                first["status"] == "partial"
                and first["result"]["access_scope"] == "public_data"
            )
            assert first["result"]["observations"] is None
            first_page = first["result"]["coverage"]["coverage"]
            assert (
                first_page["page"]["has_more"]
                and first_page["items"][0]["obs_id"] == OBS_ID
            )
            second = await call(
                client,
                "search_fxt_observations",
                coverage_args | {"cursor": first_page["page"]["next_cursor"]},
            )
            assert (
                second["result"]["coverage"]["coverage"]["items"][0]["detnam"] == "FXTB"
            )
            for args in (
                {"name": "Crab"},
                {"source_id": SOURCE, "window": WINDOW},
                coverage_args | {"radius_arcsec": 60},
            ):
                assert (await call(client, "search_fxt_observations", args))[
                    "status"
                ] == "invalid_input"

    asyncio.run(run())
    assert requests == [AUTH_PATH, FXT_POSITION_PATH, AUTH_PATH, SOURCE_PATH]


@pytest.mark.parametrize("status", [200, 403])
def test_fxt_authorization_failure_distinguishes_legacy_envelopes(
    monkeypatch, inspect_synthetic_replies, status
):
    seen = []

    def respond(request):
        seen.append(request.url.path)
        if request.url.path == AUTH_PATH:
            return auth("FXT_ACCESS") if status == 200 else auth("WXT_ACCESS")
        return httpx.Response(200, json={"error": "untrusted upstream error"})

    mock_fxt(monkeypatch, respond)

    async def run():
        async with (
            open_server(
                ServerConfig(ep_observation_mode="live"),
                credential=EPCredential(SecretStr(TOKEN)),
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            response = await call(
                client, "search_fxt_observations", {"source_id": SOURCE}
            )
            assert response["status"] == "unavailable"
            assert response["result"]["status"] == (
                "request_rejected" if status == 200 else "access_denied"
            )
            assert response["result"]["access_scope"] is None
            assert "untrusted upstream error" not in str(response)

    asyncio.run(run())
    assert seen == (
        [AUTH_PATH, SOURCE_PATH, AUTH_PATH] if status == 200 else [AUTH_PATH]
    )


def test_large_fxt_result_resource_requires_current_fxt_role(
    monkeypatch, inspect_synthetic_replies
):
    permitted = True

    def respond(request):
        if request.url.path == AUTH_PATH:
            return auth("FXT_ACCESS" if permitted else "WXT_ACCESS")
        assert request.url.path == SOURCE_PATH
        return notebook(
            "source",
            [
                {
                    "obs_id": OBS_ID,
                    "record_id": index,
                    "record_type": "fxt_so",
                    "source_id": SOURCE,
                    "detnam": "FXTA",
                    "version": "02",
                }
                for index in range(150)
            ],
        )

    mock_fxt(monkeypatch, respond)

    async def run():
        nonlocal permitted
        async with (
            open_server(
                ServerConfig(ep_observation_mode="live"),
                credential=EPCredential(SecretStr(TOKEN)),
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            result = await call(
                client, "search_fxt_observations", {"source_id": SOURCE}
            )
            assert result["result"] is None and result["details"]
            uri = AnyUrl(result["details"]["uri"])
            resource = await client.read_resource(uri)
            assert (
                OBS_ID in resource.contents[0].text
                and TOKEN not in resource.contents[0].text
            )
            permitted = False
            with pytest.raises(McpError, match="unavailable"):
                await client.read_resource(uri)

    asyncio.run(run())


def test_mcp_withholds_synthetic_fxt_results(monkeypatch):
    def respond(request):
        if request.url.path == AUTH_PATH:
            return auth("FXT_VIEW")
        assert request.url.path == SOURCE_PATH
        return notebook(
            "source",
            [
                {
                    "obs_id": OBS_ID,
                    "record_id": 132,
                    "record_type": "fxt_so",
                    "source_id": SOURCE,
                }
            ],
        )

    mock_fxt(monkeypatch, respond)

    async def run():
        async with (
            open_server(
                ServerConfig(ep_observation_mode="live"),
                credential=EPCredential(SecretStr(TOKEN)),
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            result = await call(
                client, "search_fxt_observations", {"source_id": SOURCE}
            )
            assert result["status"] == "error" and result["synthetic"]
            assert result["result"] is None and result["details"] is None
            assert result["warnings"] == ["Synthetic result withheld."]

    asyncio.run(run())


def test_observation_detail_returns_same_origin_navigation_only(monkeypatch):
    requests = []
    link = "/ep/data_center/obsevation_data/detail?version=02"

    def respond(request):
        requests.append(request.url.path)
        assert request.method == "GET" and request.url.path == VERSIONS_PATH
        assert {"tdic-token", "authorization", "cookie"}.isdisjoint(request.headers)
        assert request.url.params["detnam"] == "1"
        if request.url.params["obs_id"] == "00000000003":
            return httpx.Response(
                200, json={"latest_version": "v3", "all_versions": {"v2": link}}
            )
        if request.url.params["obs_id"] != OBS_ID:
            return httpx.Response(404, json={"error": "Not Found"})
        return httpx.Response(
            200,
            json={"latest_version": 2, "all_versions": {"2": link, "5": "/ep/other"}},
        )

    async def run():
        async with (
            open_server(ServerConfig(ep_observation_mode="live")) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            key = {"obs_id": OBS_ID}
            protected = await call(client, "get_ep_observation", {"so_id": "3181276"})
            assert protected["status"] == "unavailable"
            assert protected["result"]["status"] == "missing_credential"
            assert protected["result"]["source_observation"] is None
            assert not requests
            native_key = key | {"backend": "ep_openapi"}
            assert (await call(client, "get_ep_observation", native_key))["result"][
                "missing_selectors"
            ] == ["instrument"]
            assert (
                await call(client, "get_ep_observation", native_key | {"instrument": "WXT"})
            )["result"]["missing_selectors"] == ["detnam"]
            assert (
                await call(client, "get_ep_observation", native_key | {"instrument": "FXT"})
            )["result"]["status"] == "metadata_unsupported"
            assert not requests
            failed = await call(
                client, "search_fxt_observations", {"source_id": SOURCE}
            )
            assert failed["result"]["status"] == "missing_credential"

        async with LiveWXTNavigationProvider(
            policy=POLICY, transport=httpx.MockTransport(respond)
        ) as navigator:
            query = ObservationDetailQuery(instrument="WXT", obs_id=OBS_ID, detnam="1")
            result = await navigator.navigation(query)
            assert result.status == "ok" and result.synthetic
            assert result.navigation_access_scope == "release_unverified"
            assert result.navigation is not None
            assert result.navigation.latest_version == 2
            assert result.navigation.all_versions["2"] == link
            assert not result.complete_metadata_available
            missing = await navigator.navigation(
                query.model_copy(update={"obs_id": "00000000002"})
            )
            assert missing.status == "not_found" and missing.upstream_status == 404
            conflict = await navigator.navigation(
                query.model_copy(update={"obs_id": "00000000003"})
            )
            assert conflict.status == "invalid_response"
            assert conflict.navigation is None

    asyncio.run(run())
    assert requests == [VERSIONS_PATH] * 3


@pytest.mark.parametrize("mode", ["fixture", "offline"])
def test_observation_captures_are_labeled_and_support_both_operations(mode):
    export = (
        Path(__file__).resolve().parents[2]
        / "src/ep_mcp/adapters/data/synthetic_observations.json"
    )

    async def run():
        provider = OfflineEPObservationProvider(export, fixture=mode == "fixture")
        source = await provider.search(FXTSearchQuery(source_id=1))
        assert source.status == "ok" and source.synthetic and source.source == mode
        assert source.provenance and source.provenance.response_sha256
        assert source.observations is not None
        flux = source.observations.source_measurements[0].flux
        assert flux and flux.native_value == "1.23e-12"
        version = await provider.navigation(
            ObservationDetailQuery(
                instrument="WXT", obs_id="00000000002", detnam="CMOS01"
            )
        )
        assert version.status == "ok" and version.synthetic and version.source == mode
        absent = await provider.search(FXTSearchQuery(source_id=SOURCE))
        assert absent.status == "not_captured" and absent.observations is None

        if mode == "fixture":
            with pytest.raises(ValueError, match="Synthetic modes are disabled"):
                ServerConfig(ep_observation_mode=mode)
        else:
            config = ServerConfig(
                ep_observation_mode=mode, ep_observation_export_path=export
            )
            with pytest.raises(ConfigurationError, match="Synthetic sources are disabled"):
                async with open_server(config):
                    pytest.fail("The server accepted a synthetic observation export.")

    asyncio.run(run())


@pytest.mark.skipif(
    os.getenv("EP_OBSERVATION_LIVE") != "1",
    reason="requires opt-in anonymous TDIC requests",
)
def test_live_public_fxt_pagination_and_wxt_navigation():
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "ep_mcp",
            "--ep-observation-mode",
            "live",
            "--ep-coverage-mode",
            "live",
            "--ep-timeout",
            "15",
        ],
    )
    # EP-FXT follow-up of EP250802a (GCN 41257).
    coverage_query = {
        "position": {"ra_deg": 303.3308, "dec_deg": 24.8268, "frame": "ICRS"},
        "window": {"start": "2025-08-04T03:30:00Z", "end": "2025-08-04T07:00:00Z"},
        "page_size": 1,
    }

    async def run():
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(
                reader, writer, read_timeout_seconds=timedelta(seconds=25)
            ) as client,
        ):
            await client.initialize()
            response = await call(client, "search_fxt_observations", coverage_query)
            result = response["result"]
            page = result["coverage"]["coverage"]
            assert (
                response["status"] == "partial"
                and result["upstream_status"] == 200
                and result["access_scope"] == "public_data"
                and page["coverage_status"] == "covered"
                and page["result_complete"]
            )
            assert result["observations"] is None and not result["synthetic"]
            assert page["page"]["has_more"] and len(page["items"]) == 1
            windows = list(page["items"])
            seen_cursors = set()
            current, status = page, response["status"]
            while current["page"]["has_more"]:
                assert status == "partial"
                cursor = current["page"]["next_cursor"]
                assert cursor and cursor not in seen_cursors and len(seen_cursors) < 20
                seen_cursors.add(cursor)
                continuation = await call(
                    client,
                    "search_fxt_observations",
                    coverage_query | {"cursor": cursor},
                )
                current = continuation["result"]["coverage"]["coverage"]
                status = continuation["status"]
                assert len(current["items"]) == 1
                assert current["matched_observations"] == page["matched_observations"]
                assert current["covered_wall_time_s"] == page["covered_wall_time_s"]
                windows.extend(current["items"])

            assert status == "ok"
            assert {row["obs_id"] for row in windows} == {"06800000796"}
            assert {row["detnam"] for row in windows} == {"FXTA", "FXTB"}
            assert len(windows) == len(
                {
                    (row["detnam"], row["version"], row["start_time"], row["end_time"])
                    for row in windows
                }
            )
            assert page["matched_observations"] == 1
            starts = [datetime.fromisoformat(row["start_time"]) for row in windows]
            ends = [datetime.fromisoformat(row["end_time"]) for row in windows]
            assert min(ends) > max(starts)
            assert page["covered_wall_time_s"] == pytest.approx(
                (max(ends) - min(starts)).total_seconds(), abs=0.001
            )
            print(
                "POST /ep/api/science/coverage/query anonymous/public_data FXT HTTP 200 "
                f"obs_id=06800000796 windows={len(windows)} "
                f"wall_time_s={page['covered_wall_time_s']}"
            )

            # Second FXT follow-up of EP241101a, GCN Circular 38073.
            published = await call(
                client,
                "search_fxt_observations",
                {
                    "position": {"ra_deg": 37.7526, "dec_deg": 22.7175, "frame": "FK5_J2000"},
                    "window": {
                        "start": "2024-11-02T08:30:00Z",
                        "end": "2024-11-02T12:30:00Z",
                    },
                },
            )
            published_result = published["result"]
            page = published_result["coverage"]["coverage"]
            assert published["status"] == "ok" and published_result["upstream_status"] == 200
            assert page["coverage_status"] == "covered" and page["result_complete"]
            assert page["page"]["has_more"] is False
            assert {row["obs_id"] for row in page["items"]} == {"06800000197"}

            # Discovery observations of EP240408a and EP240305a, respectively.
            for obs_id, detnam in (
                ("13600005155", "CMOS29"),
                ("13600005096", "CMOS19"),
            ):
                response = await call(
                    client,
                    "get_ep_observation",
                    {"instrument": "WXT", "obs_id": obs_id, "detnam": detnam},
                )
                result = response["result"]
                assert result["upstream_status"] == 200 and not result["synthetic"]
                assert result["navigation_access_scope"] == "release_unverified"
                navigation = result["navigation"]
                latest = str(navigation["latest_version"])
                assert latest in navigation["all_versions"]
                assert all(
                    f"/{obs_id}/{detnam}/" in link
                    for link in navigation["all_versions"].values()
                )
                print(
                    f"GET {VERSIONS_PATH} anonymous/release_unverified WXT HTTP 200 "
                    f"obs_id={obs_id} detnam={detnam} latest={latest} "
                    f"versions={len(navigation['all_versions'])}"
                )

    asyncio.run(run())


@pytest.mark.skipif(
    os.getenv("EP_FXT_LIVE") != "1", reason="requires opt-in authorized FXT requests"
)
@pytest.mark.parametrize("branch", ["position", "source"])
def test_live_authorized_fxt(branch):
    token = os.getenv("EP_TDIC_TOKEN")
    if not token:
        pytest.skip(
            "requires an API-eligible local EP_TDIC_TOKEN with an FXT permission"
        )
    selector = {"limit": 2}
    route = FXT_SOURCE_PATH
    if branch == "position":
        if not os.getenv("EP_FXT_TEST_RA_DEG") or not os.getenv("EP_FXT_TEST_DEC_DEG"):
            pytest.skip(
                "supply a permitted FXT position in EP_FXT_TEST_RA_DEG and EP_FXT_TEST_DEC_DEG"
            )
        selector["position"] = {
            "ra_deg": float(os.environ["EP_FXT_TEST_RA_DEG"]),
            "dec_deg": float(os.environ["EP_FXT_TEST_DEC_DEG"]),
            "frame": "FK5_J2000",
        }
        route = FXT_POSITION_PATH
    else:
        if not os.getenv("EP_FXT_TEST_SOURCE_ID"):
            pytest.skip("supply a permitted EP source ID in EP_FXT_TEST_SOURCE_ID")
        selector["source_id"] = int(os.environ["EP_FXT_TEST_SOURCE_ID"])

    async def run():
        async with (
            open_server(
                ServerConfig(ep_observation_mode="live", ep_timeout=15),
                credential=EPCredential(SecretStr(token)),
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await call(client, "search_fxt_observations", selector)
            result = reply["result"]
            assert (
                result and result["status"] == "ok" and result["upstream_status"] == 200
            )
            assert result["access_scope"] == "authorized" and not result["synthetic"]
            observations = result["observations"]
            print(
                f"GET {route} tdic-token/authorized FXT HTTP 200 "
                f"rows={observations['count']} truncated={observations['truncated']}"
            )

    asyncio.run(run())
