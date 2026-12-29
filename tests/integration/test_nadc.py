"""Synthetic NADC MCP responses. No network or EP credentials."""

import asyncio
import json
import httpx
from types import SimpleNamespace
from contextlib import AsyncExitStack
from unittest.mock import AsyncMock

import pytest

from ep_mcp.adapters import nadc
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.config import ServerConfig
from ep_mcp.models.archive import Cone

REGION = Cone(
    center={"ra_deg": 23.0, "dec_deg": 4.0, "frame": "ICRS"}, radius=1.0, unit="arcmin"
)


def test_nadc_expired_certificate_in_sdk_exception_group():
    error = ExceptionGroup("SDK task failed", [httpx.ConnectError(
        "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired"
    )])
    assert nadc.failure_reason(error) == "TLS certificate expired"
    assert nadc.failure_reason(ValueError("private response payload")) == "ValueError"


def test_public_dns_ignores_non_public_answers(monkeypatch):
    monkeypatch.setattr(nadc.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        stdout="example.invalid.\n127.0.0.1\n192.168.1.1\n101.201.57.94\n"))
    assert nadc.public_dns_address() == "101.201.57.94"
    monkeypatch.setattr(nadc.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        stdout="127.0.0.1\n"))
    with pytest.raises(ValueError):
        nadc.public_dns_address()


def test_public_dns_transport_preserves_host_and_sni(monkeypatch):
    target = AsyncMock(return_value=httpx.Response(200))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", target)

    async def run():
        async with nadc.PublicDNSTransport("101.201.57.94") as transport:
            await transport.handle_async_request(httpx.Request("POST", nadc.URL, content=b"{}"))
            with pytest.raises(ValueError):
                await transport.handle_async_request(httpx.Request("GET", "https://other.example/"))

    asyncio.run(run())
    request = target.await_args.args[0]
    assert request.url.host == "101.201.57.94"
    assert request.headers["Host"] == nadc.HOST
    assert request.extensions["sni_hostname"] == nadc.HOST
    assert request.url.path == "/ai/mcp"


def synthetic(catalog, fault=None):
    row = dict(
        candidate_id="synthetic",
        catalog=catalog,
        ra_deg=23.0,
        dec_deg=4.0,
        object_type="G",
        redshift=0.0,
        raw={"redshift flag": "SPEC"},
    )
    state = dict(
        status="ok",
        completeness="complete",
        count=1,
        upstream_truncated=fault == "truncated",
        known_result_cap=1000,
    )
    if fault == "outside":
        row["dec_deg"] = 6.0
    rows = [] if fault == "empty" else [row]
    return json.dumps(
        dict(
            status="ok",
            errors=[],
            warnings=[],
            query=dict(
                ra_deg=23.0, dec_deg=4.0, radius_arcsec=60.0, catalogs=[catalog]
            ),
            units=dict(
                ra_deg="deg",
                dec_deg="deg",
                radius_arcsec="arcsec",
                redshift="dimensionless",
            ),
            data=dict(
                catalog_status={catalog: state},
                candidates_by_catalog={catalog: rows},
                candidate_count=len(rows),
                all_requested_catalogs_complete=True,
            ),
        )
    )


@pytest.mark.parametrize("catalog", ["simbad", "ned"])
def test_live_route(monkeypatch, catalog):
    request = AsyncMock(return_value=synthetic(catalog))
    monkeypatch.setattr(nadc, "_request", request)

    async def run():
        async with AsyncExitStack() as stack:
            archives = await open_archives(
                ServerConfig(
                    ep_mode="offline",
                    archive_mode="live",
                    offline_record_path="docs/examples/candidates.json",
                ),
                stack,
            )
            return await getattr(archives, catalog).cone_search(REGION)

    result = asyncio.run(run())
    request.assert_awaited_once_with(
        dict(ra_deg=23.0, dec_deg=4.0, radius_arcsec=60.0, catalogs=[catalog])
    )
    assert result.query_complete and result.endpoint == nadc.URL
    assert result.items[0].separation_arcsec == 0
    assert result.items[0].redshift == (0 if catalog == "ned" else None)
    assert result.evidence[0].response_sha256


@pytest.mark.parametrize(
    "fault", ["timeout", "invalid", "empty", "outside", "truncated"]
)
def test_fallback(monkeypatch, fault):
    request = AsyncMock(
        return_value="!" if fault == "invalid" else synthetic("ned", fault)
    )
    if fault == "timeout":
        request.side_effect = TimeoutError
    monkeypatch.setattr(nadc, "_request", request)
    native = AsyncMock()
    native.return_value.warnings = ()
    result = asyncio.run(nadc.prefer_nadc("NED", native, 100, 60)(REGION))
    native.assert_awaited_once_with(REGION)
    assert result is native.return_value and "fallback" in result.warnings[0]


@pytest.mark.parametrize(("archive_timeout", "expected"), [(30, 10), (60, 15)])
def test_simbad_reserves_documented_nadc_budget(monkeypatch, archive_timeout, expected):
    request = AsyncMock(return_value=synthetic("simbad"))
    native = AsyncMock()
    monkeypatch.setattr(nadc, "_request", request)
    observed = []
    original_timeout = asyncio.timeout

    def record_timeout(seconds):
        observed.append(seconds)
        return original_timeout(seconds)

    monkeypatch.setattr(nadc.asyncio, "timeout", record_timeout)
    result = asyncio.run(nadc.prefer_nadc("SIMBAD", native, 100, archive_timeout)(REGION))

    assert observed == [expected]
    assert result.endpoint == nadc.URL
    native.assert_not_awaited()
