import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from ep_mcp.adapters.ep_coverage import (
    COVERAGE_URL,
    LiveEPCoverageProvider,
    OfflineEPCoverageProvider,
)
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.config import parse_config
from ep_mcp.models.ep_coverage import CoverageQuery

QUERY = {
    "instrument": "FXT",
    "ra_deg": 2,
    "dec_deg": -4,
    "start_time": "2026-01-01T08:00:00+08:00",
    "end_time": "2026-01-01T08:10:00+08:00",
}
POLICY = HttpPolicy(interval_seconds=0, retries=0, max_bytes=8192)


def query(**overrides):
    return CoverageQuery.model_validate_json(json.dumps(QUERY | overrides), strict=True)


@pytest.mark.parametrize(
    "overrides",
    [
        {"start_time": "2026-01-01T08:00:00"},
        {"start_time": 1767225600},
        {"end_time": "2026-01-31T08:00:00.000001+08:00"},
        {"end_time": "2026-01-01T00:00:00Z"},
        {"end_time": "2025-12-31T23:59:59Z"},
        {"ra_deg": 360},
        {"ra_deg": "2"},
        {"dec_deg": -91},
        {"frame": "FK5_J2000"},
        {"mode": "planned"},
        {"page_size": 101},
        {"cursor": "x" * 2049},
    ],
)
def test_query_validates_time_frame_and_limits(overrides):
    with pytest.raises(ValidationError):
        query(**overrides)
    assert query(end_time="2026-01-31T00:00:00Z")


def test_public_post_mapping_pagination_and_wall_time(monkeypatch):
    monkeypatch.setenv("EP_TDIC_TOKEN", "unused-private-token")
    requests = []

    def reply(request):
        assert request.method == "POST"
        assert str(request.url) == COVERAGE_URL
        assert request.headers["accept"] == "application/json"
        assert {"authorization", "tdic-token", "cookie"}.isdisjoint(request.headers)
        body = json.loads(request.content)
        requests.append(body)
        index = len(requests)
        expected = {
            "instrument": "FXT",
            "mode": "observed",
            "ra_deg": 2.0,
            "dec_deg": -4.0,
            "start_time": "2026-01-01T00:00:00Z",
            "end_time": "2026-01-01T00:10:00Z",
            "page_size": 1,
        }
        assert body == (expected if index == 1 else expected | {"cursor": "next"})
        return httpx.Response(
            200,
            headers={"Set-Cookie": "session=ignore"},
            json={
                "instrument": "FXT",
                "mode": "observed",
                "assessment_scope": "public_data",
                "coverage_status": "covered",
                "result_complete": True,
                "missing_geometry_count": 0,
                "matched_observations": 1,
                "covered_wall_time_s": 180.0,
                "effective_exposure_s": None,
                "items": [
                    {
                        "obs_id": "00000000001",
                        "detnam": "FXTA" if index == 1 else "FXTB",
                        "version": "01",
                        "start_time": f"2026-01-01T00:0{index}:00Z",
                        "end_time": f"2026-01-01T00:0{index + 2}:00Z",
                    }
                ],
                "page": {
                    "returned_count": 1,
                    "has_more": index == 1,
                    "next_cursor": "next" if index == 1 else None,
                },
                "warnings": [],
            },
        )

    async def run():
        async with LiveEPCoverageProvider(
            transport=httpx.MockTransport(reply), policy=POLICY
        ) as provider:
            first = await provider.query_coverage(query(page_size=1))
            assert first.synthetic and first.status == "ok" and first.provenance
            assert first.provenance.source_url == COVERAGE_URL
            assert first.provenance.response_sha256
            assert first.provenance.extraction_method.startswith("POST ")
            assert (
                first.coverage and first.coverage.page.has_more and not first.truncated
            )
            second = await provider.query_coverage(
                query(page_size=1, cursor=first.coverage.page.next_cursor)
            )
            assert second.coverage and not second.coverage.page.has_more
            assert (
                second.provenance
                and first.provenance.request_sha256 != second.provenance.request_sha256
            )

        one, two = first.coverage.items[0], second.coverage.items[0]
        assert (
            one.obs_id == two.obs_id == "00000000001"
            and one.version == two.version == "01"
        )
        assert one.end_time > two.start_time
        assert (
            sum((row.end_time - row.start_time).total_seconds() for row in (one, two))
            == 240
        )
        assert (
            first.coverage.covered_wall_time_s
            == second.coverage.covered_wall_time_s
            == 180
        )
        assert (
            first.coverage.matched_observations
            == second.coverage.matched_observations
            == 1
        )
        assert (
            first.coverage.effective_exposure_s
            is second.coverage.effective_exposure_s
            is None
        )

    asyncio.run(run())
    assert len(requests) == 2


@pytest.mark.parametrize(
    ("http_status", "expected"),
    [
        (401, "access_denied"),
        (403, "access_denied"),
        (409, "stale_cursor"),
        (413, "query_too_broad"),
        (422, "invalid_request"),
        (502, "unavailable"),
        (302, "unavailable"),
        (200, "invalid_response"),
    ],
)
def test_errors_are_distinct_and_omit_upstream_error_text(http_status, expected):
    requests = []

    def reply(request):
        requests.append(request.url)
        return httpx.Response(
            http_status,
            text="untrusted body",
            headers={"Location": "https://example.invalid"},
        )

    async def run():
        async with LiveEPCoverageProvider(
            transport=httpx.MockTransport(reply), policy=POLICY
        ) as provider:
            return await provider.query_coverage(query())

    result = asyncio.run(run())
    assert result.status == expected and result.coverage is None and result.synthetic
    assert result.upstream_status == http_status
    assert result.truncated is (http_status == 413)
    assert "untrusted body" not in result.model_dump_json()
    assert len(requests) == 1


@pytest.mark.parametrize(
    "override",
    [
        {"assessment_scope": "authorized"},
        {"instrument": "WXT"},
        {"missing_geometry_count": 1, "result_complete": True},
        {"effective_exposure_s": 60},
        {"page": {"returned_count": 2, "has_more": True, "next_cursor": "same"}},
        {
            "items": [
                {
                    "obs_id": 1,
                    "detnam": "FXTA",
                    **{
                        "start_time": "2026-01-01T00:01:00Z",
                        "end_time": "2026-01-01T00:02:00Z",
                    },
                }
            ]
        },
    ],
)
def test_rejects_coverage_responses_outside_the_contract(override):
    async def run():
        fixture = await OfflineEPCoverageProvider(fixture=True).query_coverage(query())
        assert fixture.coverage
        wire = fixture.coverage.model_dump(mode="json") | override
        async with LiveEPCoverageProvider(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=wire)),
            policy=POLICY,
        ) as provider:
            return await provider.query_coverage(query(cursor="same"))

    result = asyncio.run(run())
    assert result.status == "invalid_response" and result.coverage is None


def test_offline_replay_and_uncaptured_query(tmp_path: Path):
    async def run():
        source = OfflineEPCoverageProvider(fixture=True)
        empty = await source.query_coverage(query(instrument="WXT"))
        assert empty.synthetic and empty.source == "fixture" and empty.coverage
        path = tmp_path / "coverage.json"
        path.write_text(
            json.dumps(
                {
                    "schema_version": "1",
                    "synthetic": True,
                    "captured_at": "2026-01-01T00:00:00Z",
                    "entries": [
                        {
                            "query": query(instrument="WXT").upstream_body(),
                            "response": empty.coverage.model_dump(mode="json"),
                        }
                    ],
                }
            )
        )
        offline = OfflineEPCoverageProvider(path)
        found = await offline.query_coverage(query(instrument="WXT"))
        missing = await offline.query_coverage(query(instrument="WXT", page_size=1))
        assert (
            found.coverage == empty.coverage
            and found.source == "offline"
            and found.synthetic
        )
        assert (
            found.provenance
            and found.provenance.extraction_method
            == "normalized public coverage export page"
        )
        assert missing.status == "not_captured" and missing.coverage is None

    asyncio.run(run())


def test_coverage_mode_can_be_live_without_live_candidates():
    config = parse_config(["--ep-mode", "fixture", "--ep-coverage-mode", "live"])
    assert config.coverage_mode == "live"
    assert config.ep_mode == "fixture" and config.ep_query is None


def test_coverage_policy_follows_configured_timeout():
    """覆盖查询的读取预算必须跟随 --ep-timeout。

    密集的 30 天 FXT 窗口约 15–16 秒返回，而 HttpPolicy 的 read 默认 15 秒，
    曾导致真实结果被误报为 unavailable。
    """
    from ep_mcp.config import ServerConfig
    from ep_mcp.server import coverage_policy

    policy = coverage_policy(ServerConfig(ep_timeout=42))
    assert policy.total_seconds == 42
    assert policy.read_seconds == 42
