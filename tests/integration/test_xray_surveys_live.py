"""Opt-in checks against the VizieR mirror and eRODat DR1."""

import asyncio
import os

import pytest

from ep_mcp.adapters.xray_surveys import (
    ErositaLimitProvider,
    ErositaProvider,
    RosatProvider,
)
from ep_mcp.models.archive import EquatorialPosition


@pytest.mark.skipif(
    os.environ.get("EP_XRAY_SURVEYS_LIVE") != "1",
    reason="requires public archive access",
)
@pytest.mark.parametrize(
    "provider,ra,dec,quantity",
    [
        (RosatProvider, 187.2779, 2.0524, "count_rate"),
        (ErositaProvider, 140.7857, -61.7383, "energy_flux"),
        (ErositaLimitProvider, 194.0, -5.7, "energy_flux"),
    ],
)
def test_published_measurement(provider, ra, dec, quantity):
    async def query():
        async with provider() as client:
            return await client.query_history(
                EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="ICRS")
            )

    result = asyncio.run(query())
    assert result.outcome.status == "ok", result.outcome
    assert any(i.quantity == quantity and i.measurement.value > 0 for i in result.items)


@pytest.mark.skipif(
    os.environ.get("EP_XRAY_SURVEYS_LIVE") != "1",
    reason="requires public archive access",
)
@pytest.mark.parametrize("catalog", ["DR1_Main", "DR1_Hard", "DR2_Main", "DR2_Hard"])
def test_centaurus_a(catalog):
    from ep_mcp.adapters.mission_tables import ErositaCatalogueProvider

    async def query():
        async with ErositaCatalogueProvider(catalog) as client:
            return await client.query_history(
                EquatorialPosition(ra_deg=201.365, dec_deg=-43.019, frame="ICRS")
            )

    result = asyncio.run(query())
    assert result.outcome.status == ("partial" if catalog == "DR2_Hard" else "ok"), (
        result.outcome
    )
    assert any(
        m.original["separation_arcsec"] < 30 and m.detection_likelihood is not None
        for m in result.items
    )
    assert result.outcome.release == catalog


@pytest.mark.skipif(
    os.environ.get("EP_XRAY_SURVEYS_LIVE") != "1",
    reason="requires public archive access",
)
@pytest.mark.parametrize("case", ["pointed", "coverage", "upper_limit", "dr2_limit"])
def test_mission_queries(case):
    from ep_mcp.adapters.mission_tables import (
        RosatCoverageProvider,
        RosatPleiadesProvider,
    )
    from ep_mcp.adapters.xray_surveys import RosatPointedProvider
    from ep_mcp.models.archive import Cone

    p = EquatorialPosition(ra_deg=187.2779, dec_deg=2.0524, frame="ICRS")

    async def query():
        if case == "coverage":
            async with RosatCoverageProvider() as client:
                return await client.query_coverage(
                    Cone(center=p, radius=4.5, unit="arcmin")
                )
        if case == "pointed":
            async with RosatPointedProvider(limit=1000) as client:
                return await client.query_history(p)
        if case == "dr2_limit":
            async with ErositaLimitProvider(release="DR2_eRASSc3") as client:
                return await client.query_history(
                    EquatorialPosition(ra_deg=194, dec_deg=-5.7, frame="ICRS")
                )
        async with RosatPleiadesProvider(radius_arcsec=2) as client:
            return await client.query_history(
                EquatorialPosition(
                    ra_deg=56.70291667, dec_deg=23.06902778, frame="ICRS"
                )
            )

    result = asyncio.run(query())
    assert result.outcome.status == (
        "nondetection" if case == "upper_limit" else "ok"
    ), result.outcome
    assert result.items
    if case in ("coverage", "pointed"):
        assert all(i.observation_id and i.instrument for i in result.items)
    else:
        assert all(i.kind == "upper_limit" for i in result.items)
