"""Verify processed WXT positional errors against real published sightlines."""

import asyncio
import os
from datetime import datetime, timedelta
from importlib.resources import files

import pytest
from pydantic import SecretStr

from ep_mcp.adapters.live_ep import LiveEPProvider
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.ep_api import CandidateQuery
from ep_mcp.models.tdic import RecentWXT
from ep_mcp.services.metadata import MetadataResolver

pytestmark = pytest.mark.skipif(
    os.getenv("EP_TDIC_LIVE") != "1" or not os.getenv("EP_TDIC_TOKEN"),
    reason="requires opt-in authorized TDIC access",
)

# Discovery times and coordinates from the cited EP team circulars.
CASES = [
    ("EP240315a", 35931, "2024-03-15T20:10:44Z", 141.644, -9.547, ()),
    ("EP240414a", 36091, "2024-04-14T09:50:12Z", 191.498, -9.695, ()),
    ("EP241021a", 37834, "2024-10-21T05:07:56Z", 28.852, 5.957, ()),
    (
        "EP241206a",
        38457,
        "2024-12-06T16:34:47Z",
        34.702,
        38.914,
        ("11900018538", "11908897056"),
    ),
    ("EP240408a", 36053, "2024-04-08T17:56:30Z", 158.840, -35.749, ()),
]


@pytest.mark.parametrize(
    "event,circular,stamp,ra,dec,obs_ids", CASES, ids=[c[0] for c in CASES]
)
def test_published_wxt_pos_err(event, circular, stamp, ra, dec, obs_ids):
    async def run():
        epoch = datetime.fromisoformat(stamp)
        query = CandidateQuery(
            start=epoch - timedelta(hours=12),
            end=epoch + timedelta(hours=12),
            cone={
                "center": {"ra_deg": ra, "dec_deg": dec, "frame": "FK5_J2000"},
                "radius": 0.1,
                "unit": "deg",
            },
        )
        policy = files("ep_mcp.services").joinpath("data/scientific_defaults.yaml")
        async with LiveEPProvider(
            MetadataResolver(policy), None, SecretStr(os.environ["EP_TDIC_TOKEN"])
        ) as ep:
            batch = await ep.search_candidates(query)
            assert batch.observations, (
                f"No processed WXT rows near {event} (GCN {circular})"
            )
            if obs_ids:
                assert set(obs_ids).issubset(
                    {row.identity.obs_id for row in batch.observations}
                )
            for row in batch.observations:
                assert row.identity.id and not row.provenance.quarantined
                so_id = int(row.identity.id)
                document, _ = await ep.source_observation_detail(so_id)
                detail = ep.detail_measurement(document, so_id)
                assert detail.obs_id == row.identity.obs_id
                recent = await read_processed(
                    ep, RecentWXT(after_so_id=so_id - 1, limit=1)
                )
                (item,) = recent.native["data"]
                assert item["so_id"] == so_id
                assert (
                    item["pos_err"] == detail.pos_err
                    and recent.pos_err_unit == "arcmin"
                )
                assert detail.pos_err is not None
                assert row.metadata["native_pos_err_unit"].value == "arcsec"
                assert row.localization.reported_radius_arcsec.value == round(
                    detail.pos_err * 60, 3
                )

    asyncio.run(run())
