"""Optional read-only NED benchmark. Catalogue revisions may change the values."""

import asyncio
import os

import pytest

from ep_mcp.adapters.ned import NedProvider
from ep_mcp.models.archive import Cone, EquatorialPosition


@pytest.mark.skipif(os.getenv("EP_NED_LIVE") != "1", reason="set EP_NED_LIVE=1")
def test_live_ned_benchmark():
    async def run():
        async with NedProvider(limit=5) as provider:
            for name, kind, z in [
                ("NGC 4151", "G", 0.00333),
                ("3C 273", "QSO", 0.15834),
                ("M 33", "G", -0.000598),
                ("Abell 1656", "GClstr", 0.024),
            ]:
                result = await provider.resolve_name(name)
                assert result.outcome.status == "ok", result.outcome.detail
                (row,) = result.items
                assert row.object_type == kind and row.redshift == pytest.approx(
                    z, rel=0.01
                )
                if name == "NGC 4151":
                    assert "Sy" in row.classifications["activity"]
                if name == "M 33":
                    assert "activity" not in row.classifications
            for ra, dec, radius, empty in [
                (13.12345, -52.54321, 0.001, True),
                (182.63575, 39.40573, 0.1, False),
            ]:
                result = await provider.cone_search(
                    Cone(
                        center=EquatorialPosition(
                            ra_deg=ra, dec_deg=dec, frame="FK5_J2000"
                        ),
                        radius=radius,
                        unit="arcmin",
                    )
                )
                if empty:
                    assert result.outcome.status == "empty" and not result.items
                else:
                    assert (
                        result.items
                        and result.outcome.status in ("ok", "partial")
                        and not result.warnings
                    )

    asyncio.run(run())
