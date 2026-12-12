"""Opt-in Gaia DR3 TAP lookup and catalogue-epoch cone around Proxima Centauri."""

import asyncio
import os

import pytest
from ep_mcp.adapters.gaia import GaiaProvider
from ep_mcp.models.archive import Cone, EquatorialPosition


@pytest.mark.skipif(os.getenv("EP_GAIA_LIVE") != "1", reason="requires live Gaia TAP")
@pytest.mark.parametrize("archive", ["esa", "aip"])
def test_proxima(archive):
    async def run():
        async with GaiaProvider(archive=archive) as gaia:
            name = "Gaia DR3 5853498713190525696"
            result = await gaia.resolve_name(name)
            assert result.outcome.status == "ok", result.outcome
            (star,) = result.items
            assert star.original["parallax"] > 0 and star.original["parallax_error"] > 0
            if archive == "esa":
                assert star.original["r_med_geo"] > 0
            else:
                assert star.original["ra_error"] > 0 and star.original["dec_error"] > 0
                assert -1 <= star.original["ra_dec_corr"] <= 1
            loc = star.localization
            cone = Cone(
                center=EquatorialPosition(
                    ra_deg=loc.ra_deg, dec_deg=loc.dec_deg, frame="ICRS"
                ),
                radius=2,
                unit="arcsec",
            )
            nearby = await gaia.cone_search(cone)
            assert nearby.outcome.status == "ok", nearby.outcome
            assert any(item.name == name for item in nearby.items)

    asyncio.run(run())


@pytest.mark.skipif(os.getenv("EP_GAIA_LIVE") != "1", reason="requires live Gaia TAP")
@pytest.mark.parametrize("archive", ["esa", "aip"])
def test_bounded_continuation(archive):
    async def run():
        async with GaiaProvider(archive=archive, page_size=3, limit=7) as gaia:
            return await gaia.cone_search(
                Cone(
                    center=EquatorialPosition(
                        ra_deg=77.663, dec_deg=16.517, frame="ICRS"
                    ),
                    radius=169,
                    unit="arcsec",
                )
            )

    result = asyncio.run(run())
    assert result.returned_count == 7, result.outcome
    assert len(result.evidence) == (6 if archive == "esa" else 3)
    ids = [int(item.original["source_id"]) for item in result.items]
    assert ids == sorted(set(ids)) and result.truncated and not result.query_complete
