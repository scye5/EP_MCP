"""Opt-in real EP260927a positive control for published archive contracts.

Set EP260927A_LIVE=1 for direct public archive tests. Set EP260927A_MCP_URL
to an authorized Streamable HTTP endpoint for the remote test.
Use EP_HTTP_ACCESS_TOKEN or MCP_GATEWAY_AUTH_TOKEN for authentication.
"""

import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import AnyUrl

from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.nadc_erosita import nadc_erosita
from ep_mcp.adapters.xray_surveys import ErositaProvider
from ep_mcp.models.archive import Cone, EquatorialPosition

# GCN 45779; the historical source is not the preferred transient counterpart.
GCN = "https://gcn.nasa.gov/circulars/45779"
POSITION = EquatorialPosition(ra_deg=31.833, dec_deg=-27.169, frame="FK5_J2000")
CONE = Cone(center=POSITION, radius=210, unit="arcsec")
SOURCE = "1eRASS J020729.2-271052"
FLUX = 4.32854924e-13


def assert_detection(items):
    item = next(
        row
        for row in items
        if row.provenance[0].record_id == SOURCE
        or row.original.get("row", {}).get("iauname") == SOURCE
    )
    assert item.kind == "detection" and item.quantity == "energy_flux"
    assert item.band.low_kev == 0.2 and item.band.high_kev == 2.3
    assert item.measurement.value == pytest.approx(FLUX, rel=1e-5, abs=0)
    if item.confidence_convention == "1-sigma combined flux error":
        assert item.measurement.error_plus == pytest.approx(
            5.04577832e-14, rel=1e-5, abs=0
        )
    else:
        assert item.confidence_convention == "catalogue 1-sigma errors"
        assert item.measurement.error_plus > 0
    assert item.provenance[0].source_url


@pytest.mark.skipif(
    os.getenv("EP260927A_LIVE") != "1", reason="requires real public archives"
)
@pytest.mark.parametrize("route", ["nadc", "vizier", "hiligt_slew"])
def test_ep260927a_public_archives(route):
    async def query():
        if route == "nadc":
            return await nadc_erosita(CONE, 25, 20)
        if route == "vizier":
            async with ErositaProvider(limit=25) as provider:
                return await provider.cone_search(CONE)
        # Reproduce the independently verified historical upper limit in the GCN discussion.
        async with HiligtProvider("XMMslew", sigma=2, power_law_slope=2) as provider:
            p = POSITION.model_copy(update={"frame": "ICRS"})
            return await provider.query_history(p)

    result = asyncio.run(query())
    print(route, result.outcome.status, result.outcome.detail, result.endpoint)
    if route == "hiligt_slew":
        assert result.outcome.status in ("ok", "partial", "nondetection")
        item = next(
            row
            for row in result.items
            if row.observation_id == "9478600006"
            and row.quantity == "energy_flux"
            and row.band.low_kev == 0.2
            and row.band.high_kev == 12
        )
        assert item.kind == "upper_limit"
        assert item.measurement.value == pytest.approx(7.794908847e-13, rel=1e-5, abs=0)
        assert (
            item.confidence_convention
            == "HiLIGT reported upper-limit significance 2 sigma"
        )
        assert item.spectral_model == "power law, slope 2"
        assert item.absorption == "NH = 3e+20 cm^-2"
    else:
        assert result.outcome.status == "ok", result.outcome
        assert_detection(result.items)


@pytest.mark.skipif(
    os.getenv("EP260927A_MCP_URL") is None, reason="requires authorized remote MCP"
)
def test_ep260927a_remote_history(tmp_path: Path):
    """Verify production defaults and provider diagnostics through Streamable HTTP."""
    from ep_mcp.models.archive import XRayMeasurement

    async def query():
        url = os.environ["EP260927A_MCP_URL"]
        headers = {}
        if token := os.getenv("MCP_GATEWAY_AUTH_TOKEN"):
            headers["Authorization"] = f"Bearer {token}"
        elif token := os.getenv("EP_HTTP_ACCESS_TOKEN"):
            headers["X-EP-MCP-Access-Token"] = token
        async with (
            httpx.AsyncClient(headers=headers, timeout=300, trust_env=False) as http,
            streamable_http_client(url, http_client=http) as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            reply = await session.call_tool(
                "get_historical_xray_constraints",
                {
                    "position": POSITION.model_dump(mode="json"),
                    "radius_arcsec": 210,
                },
            )
            assert not reply.isError and reply.structuredContent
            body = reply.structuredContent
            assert body["archive_mode"] == "live" and body["synthetic"] is False
            (tmp_path / "reply.json").write_text(json.dumps(body, indent=2))
            detail = body.get("result")
            if not detail:
                resource = await session.read_resource(AnyUrl(body["details"]["uri"]))
                detail = json.loads(resource.contents[0].text)
            (tmp_path / "history.json").write_text(json.dumps(detail, indent=2))
            queries = detail["measurements"]
            assert any(
                q["outcome"]["provider"] == "eROSITA"
                and q["outcome"]["operation"] == "query_history"
                for q in queries
            )
            items = [
                XRayMeasurement.model_validate(row)
                for q in queries
                for row in q["items"]
            ]
            assert_detection(items)
            slew = [
                row
                for row in items
                if row.original.get("archive_mission") == "XMMslew"
                and row.quantity == "energy_flux"
            ]
            assert {row.observation_id for row in slew} >= {"9156800002", "9478600006"}
            assert all(
                row.band
                and row.confidence_convention
                and row.spectral_model
                and row.absorption
                for row in slew if row.kind == "upper_limit"
            )
            print(
                [
                    (
                        q["outcome"]["provider"],
                        q["outcome"]["status"],
                        q["outcome"]["query"].get("parameters", {}).get("mission"),
                        len(q["items"]),
                    )
                    for q in queries
                ]
            )

            # The Gaia ID in GCN belongs to the historical X-ray source.
            catalogue_position = {
                "ra_deg": 31.87197010214,
                "dec_deg": -27.1813113842,
                "frame": "ICRS",
            }
            reply = await session.call_tool(
                "search_catalog_counterparts",
                {
                    "position": catalogue_position,
                    "search": {
                        "frame": "ICRS",
                        "radius_override_arcsec": 10,
                        "rationale": "GCN 45779 historical source association check",
                    },
                },
            )
            assert not reply.isError and reply.structuredContent
            body = reply.structuredContent
            assert body["archive_mode"] == "live" and body["synthetic"] is False
            (tmp_path / "catalogue-reply.json").write_text(json.dumps(body, indent=2))
            detail = body.get("result")
            if not detail:
                resource = await session.read_resource(AnyUrl(body["details"]["uri"]))
                detail = json.loads(resource.contents[0].text)
            (tmp_path / "catalogue.json").write_text(json.dumps(detail, indent=2))
            gaia = next(
                q for q in detail["queries"] if q["outcome"]["provider"] == "Gaia"
            )
            assert any(
                row["name"] == "Gaia DR3 5117556925932530176" for row in gaia["items"]
            )
            print(
                "Gaia", gaia["outcome"]["status"], len(gaia["items"]), gaia["endpoint"]
            )

    asyncio.run(query())
