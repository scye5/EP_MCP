"""Opt-in TDIC reads using caller-selected, authorized real metadata and products."""

import asyncio
import os

import pytest
from pydantic import SecretStr

from ep_mcp.adapters.live_ep import AuthenticatedTDIC
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.tdic import FirstObservation, ProcessedProduct, TAHistory, WXTHistory

pytestmark = pytest.mark.skipif(
    os.getenv("EP_TDIC_LIVE") != "1" or not os.getenv("EP_TDIC_TOKEN"),
    reason="requires opt-in authorized TDIC access",
)


def _provider(role: str) -> AuthenticatedTDIC:
    return AuthenticatedTDIC(
        SecretStr(os.environ["EP_TDIC_TOKEN"]),
        permissions=(role,),
        denial_message="TDIC permission required.",
    )


def test_history_for_authorized_so():
    if not os.getenv("EP_TDIC_TEST_SO_ID"):
        pytest.skip(
            "select an authorized WXT detection with TA history and a source ID"
        )

    async def run():
        so_id = int(os.environ["EP_TDIC_TEST_SO_ID"])
        async with _provider("TA_TOOLS") as provider:
            body, _ = await provider._read(
                f"/ep/api/datacenter/source_observation/{so_id}"
            )
            row = body["data"]
            assert row["so_id"] == so_id
            ta = await read_processed(provider, TAHistory(so_id=so_id))
            assert ta.native["data"]
            assert all(
                "ta" not in record and "ta_id" not in record
                for record in ta.native["data"]
            )
            first = await read_processed(
                provider, FirstObservation(source_id=row["source_id"])
            )
            assert first.native["data"]["first_obs_date"]
            history = await read_processed(
                provider,
                WXTHistory(
                    ra=row["ra"],
                    dec=row["dec"],
                    radius_arcsec=210,
                    obs_time_before=row["obs_start"],
                ),
            )
            assert all(r["so_id"] != so_id for r in history.native["data"])

    asyncio.run(run())


@pytest.mark.parametrize("product_type", ["LC", "PHA"])
def test_authorized_fxt_table(product_type):
    if not os.getenv("EP_TDIC_TEST_FXT_SELECTOR"):
        pytest.skip("supply authorized FXT obs_id,detnam,HLver for both LC and PHA")

    async def run():
        obs_id, detnam, version = os.environ["EP_TDIC_TEST_FXT_SELECTOR"].split(",")
        query = ProcessedProduct(
            instrument="FXT",
            obs_id=obs_id,
            detnam=detnam,
            version=version,
            product_type=product_type,
            limit=2,
        )
        async with _provider("FXT_ACCESS") as provider:
            manifest = await read_processed(provider, query)
            assert manifest.native["data"]
            query.product_id = manifest.native["data"][0]["product_id"]
            result = await read_processed(provider, query)
            assert result.content_provenance.response_sha256
            table = result.native["table"]
            assert 0 < len(table["rows"]) <= 2
            assert ("TIME" if product_type == "LC" else "CHANNEL") in table["rows"][0]

    asyncio.run(run())
