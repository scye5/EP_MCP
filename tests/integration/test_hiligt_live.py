"""Opt-in bounded replays of the currently observed ESA interactive-client protocol."""

import asyncio
import os

import pytest
from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.models.archive import EquatorialPosition


@pytest.mark.skipif(
    os.environ.get("EP_HILIGT_LIVE") != "1", reason="requires live ESA client backend"
)
@pytest.mark.parametrize(
    "mission,ra,dec,kind",
    [
        ("RosatSurvey", 187.2779, 2.0524, "detection"),
        ("RosatSurvey", 15.234, 5.678, "upper_limit"),
        ("eROSITA", 201.365, -43.019, "detection"),
    ],
)
def test_history(mission, ra, dec, kind):
    async def query():
        async with HiligtProvider(mission) as client:
            return await client.query_history(
                EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="ICRS")
            )

    result = asyncio.run(query())
    assert result.outcome.status == (
        "nondetection" if kind == "upper_limit" else "ok"
    ), result.outcome
    assert all(m.kind == kind and m.epoch and m.observation_id for m in result.items)
    assert any(
        m.quantity == "energy_flux" and m.measurement.value > 0 for m in result.items
    )
