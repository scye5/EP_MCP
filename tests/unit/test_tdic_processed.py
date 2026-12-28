"""Synthetic transport checks only. Live scientific acceptance uses the private export."""

import asyncio
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import (
    AUTH_PATH,
    CANDIDATES_PATH,
    AuthenticatedTDIC,
    LiveEPError,
    LiveEPProvider,
)
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.ep_api import CandidateQuery
from ep_mcp.models.tdic import LatestTA, MeasuredFXT, RecentWXT
from ep_mcp.services.measurement_validation import validate_observation_metadata
from ep_mcp.services.metadata import MetadataResolver

AUTH = {
    "authenticated": True,
    "user": {"id": 1, "permissions": ["WXT_ACCESS", "FXT_VIEW"]},
}
TOKEN = SecretStr("synthetic-tdic-test")
ROW = dict(
    so_id=8,
    obs_id="001",
    source_id=2,
    obs_start="2000-01-01T00:00:00Z",
    flux=0,
    flux_err=1,
    ra=1,
    dec=2,
    pos_err=3,
    n_blocks=1,
    is_variable=False,
)


@pytest.mark.parametrize("center_ra", [None, 1, 2])
def test_older_revision_keeps_raw_payload_and_window(center_ra):
    def handle(req):
        if req.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        if req.url.path == CANDIDATES_PATH:
            return httpx.Response(200, json=[])
        key = int(req.url.path.split("/")[-1])
        row = ROW if key != 9 else ROW | dict(so_id=9, obs_start="2000-01-02T00:00:00Z")
        return httpx.Response(200, json={"data": row})

    async def run():
        cone = (
            None
            if center_ra is None
            else {
                "center": {"ra_deg": center_ra, "dec_deg": 2, "frame": "FK5_J2000"},
                "radius": 210,
                "unit": "arcsec",
            }
        )
        query = CandidateQuery(
            start="1999-12-31T00:00:00Z", end="2000-01-02T00:00:00Z", cone=cone
        )
        async with LiveEPProvider(
            MetadataResolver(Path("config/scientific_defaults.yaml")),
            query,
            TOKEN,
            policy=HttpPolicy(interval_seconds=0),
            transport=httpx.MockTransport(handle),
        ) as provider:
            await provider.resolve_missing("8")
            obs = provider.get_candidate("8")
            if center_ra == 2:
                assert obs is None
                return
            assert obs.identity.id == obs.identity.so_id == "8"
            assert obs.provenance.payload == ROW
            assert obs.provenance.locators["timing.obs_time"] == "obs_start"
            assert obs.photometry.flux == 0
            assert obs.metadata["native_pos_err_unit"].value == "arcmin"
            assert obs.metadata["native_pos_err_unit"].status == "confirmed"
            assert obs.metadata["pos_err_containment_probability"].value == 0.9
            assert obs.localization.reported_radius_arcsec.value == 180
            assert obs.localization.radius_arcsec.value == 210
            assert validate_observation_metadata(obs).valid
            assert not list(provider.list_candidates())
            await provider.resolve_missing("9")
            assert provider.get_candidate("9") is None
            with pytest.raises(LiveEPError, match="different SO"):
                await provider.resolve_missing("10")

    asyncio.run(run())


def test_pages_and_decisions():
    def handle(req):
        params = dict(req.url.params)
        if req.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        if req.url.path.endswith("/ta_decisions"):
            assert params == {"so_ids": "8,9"}
            return httpx.Response(200, json={"data": []})
        if req.url.path.endswith("/recent"):
            assert params["created_after"] == "2000-01-01T00:00:00+00:00"
            return httpx.Response(
                200, json=dict(data=[ROW], count=1, has_more=True, next_after_so_id=8)
            )
        assert req.url.path.endswith("/fxt_source_observations")
        if "source_id" not in params:
            assert params["radius"] == "210.0"
        return httpx.Response(
            200,
            json=dict(
                data=[
                    dict(fxt_so_id=7, source_id=2, obs_id="002", flux=0, flux_err=None)
                ],
                count=1,
                has_more=False,
                next_after_fxt_so_id=7,
            ),
        )

    async def run():
        async with AuthenticatedTDIC(
            TOKEN,
            permissions=("WXT_ACCESS", "FXT_VIEW"),
            denial_message="denied",
            policy=HttpPolicy(interval_seconds=0),
            transport=httpx.MockTransport(handle),
        ) as provider:
            recent = await read_processed(
                provider, RecentWXT(created_after="2000-01-01T08:00:00+08:00")
            )
            assert recent.synthetic and recent.native["data"] == [ROW]
            ta = await read_processed(provider, LatestTA(so_ids=[8, 9]))
            assert ta.native["data"] == []
            for q in [
                MeasuredFXT(source_id=2),
                MeasuredFXT(ra=1, dec=2, radius_arcsec=210),
            ]:
                page = await read_processed(provider, q)
                assert page.native["data"][0]["flux"] == 0
            with pytest.raises(LiveEPError):
                await read_processed(provider, MeasuredFXT(source_id=3))
            with pytest.raises(LiveEPError):
                await read_processed(
                    provider, MeasuredFXT(source_id=2, after_fxt_so_id=7)
                )

    asyncio.run(run())


def test_selectors():
    for model, params in [
        (LatestTA, dict(so_ids=[1] * 101)),
        (RecentWXT, dict(limit=501)),
        (MeasuredFXT, dict(source_id=1, ra=0)),
        (MeasuredFXT, dict(dec=1)),
    ]:
        with pytest.raises(ValidationError):
            model(**params)
