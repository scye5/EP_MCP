import asyncio
import os

import pytest
from astropy.table import Table
from mcp.shared.memory import create_connected_server_and_client_session

from ep_mcp.adapters.epsa import COLUMNS, EPSAProvider
from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server
from ep_mcp.tools.registration import Publication

OBS_ID = "00000000001"


def test_existing_tools_route_public_archive_queries(monkeypatch):
    queries = []
    data = Table(
        rows=[
            (
                OBS_ID,
                "FXT",
                "SYNTHETIC",
                2.0,
                -4.0,
                "61000",
                "61001",
                "pha",
                3,
                "synthetic.pha",
                "https://emds.esac.esa.int/test",
            )
        ],
        names=COLUMNS,
    )

    def tap(adql, maxrec, timeout):
        queries.append(adql)
        return data, False

    monkeypatch.setattr(
        "ep_mcp.server.EPSAProvider",
        lambda timeout, concurrency: EPSAProvider(
            timeout, concurrency, tap=tap, synthetic=True
        ),
    )
    monkeypatch.setattr(
        Publication, "_withhold_synthetic", staticmethod(lambda reply, details: False)
    )

    async def run():
        config = ServerConfig(
            archive_mode="live",
            ep_product_mode="offline",
            ep_coverage_mode="offline",
            ep_observation_mode="offline",
        )
        async with open_server(config) as server:
            async with create_connected_server_and_client_session(server) as session:

                async def call(name, **args):
                    reply = await session.call_tool(name, arguments=args)
                    assert reply.structuredContent is not None
                    return reply.structuredContent

                native = await call("get_data_inventory", obs_id=OBS_ID)
                assert not queries and "selections" in native["result"]

                inventory = await call(
                    "get_data_inventory", target_name="synthetic", backend="astroquery"
                )
                assert inventory["result"]["items"][0]["obs_id"] == OBS_ID
                assert inventory["synthetic"] and inventory["result"]["synthetic"]
                assert inventory["result"]["items"][0]["t_min"] == "61000"

                detail = await call(
                    "get_ep_observation", obs_id=OBS_ID, backend="astroquery"
                )
                assert detail["status"] == "ok"
                assert f"obs_id = '{OBS_ID}'" in queries[-1]
                automatic = await call("get_ep_observation", obs_id=OBS_ID)
                assert automatic["status"] == "ok"
                assert automatic["result"]["items"] == detail["result"]["items"]

                product = await call(
                    "get_data_product_reference",
                    obs_id=OBS_ID,
                    instrument="FXT",
                    product_type="PHA",
                    level=3,
                    detnam="FXTA",
                    version="01",
                    backend="astroquery",
                )
                assert product["status"] == "partial"
                assert "detector, level and version" in product["warnings"][0]
                assert (
                    "instrument_name = 'FXT' AND dataproduct_type = 'pha'"
                    in queries[-1]
                )

                position = {"ra_deg": 2.0, "dec_deg": -4.0, "frame": "ICRS"}
                fxt = await call(
                    "search_fxt_observations",
                    position=position,
                    radius_arcsec=36,
                    backend="astroquery",
                )
                assert fxt["result"]["access_scope"] == "esa_public_product_metadata"
                assert "CIRCLE('ICRS',2.0,-4.0,0.01)" in queries[-1]

                for name, args in (
                    ("search_fxt_observations", {"source_id": 1}),
                    ("get_ep_observation", {"so_id": 1}),
                ):
                    unsupported = await call(name, backend="astroquery", **args)
                    assert unsupported["status"] == "invalid_input"
                assert len(queries) == 5

    asyncio.run(run())


@pytest.mark.skipif(
    os.getenv("EP_RUN_LIVE_EPSA") != "1", reason="requires public ESA TAP access"
)
def test_epsa_public_observation_metadata_live():
    # The Astroquery EPSA documentation uses this public observation in get_products.
    result = asyncio.run(EPSAProvider(20, 1).search(obs_id="11900008319", limit=2))
    assert result.status in ("ok", "partial"), result.detail
    assert result.items and all(row.obs_id == "11900008319" for row in result.items)
    assert not result.synthetic
