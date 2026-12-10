import asyncio
import os
from datetime import UTC, datetime
from importlib.resources import files

import httpx
import pytest
from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.adapters.ep_manifest import LiveEPManifestProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.config import ServerConfig
from ep_mcp.models.measurement_report import EPMeasurementValidationReport
from ep_mcp.models.observation import SourceContext, SourceObservation
from ep_mcp.server import open_server
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize
from ep_mcp.services.product_manifest import PRODUCTS_PATH

TOOL = "get_data_product_reference"
SELECTOR = {
    "instrument": "WXT",
    "obs_id": "00000000001",
    "level": 3,
    "detnam": "CMOS01",
    "version": "01",
    "product_type": "PHA",
}
MANIFEST_PATH = PRODUCTS_PATH.format(**SELECTOR)
CONTENT = "/ep/api/science/products/synthetic-pha/content"


def synthetic_observation():
    context = SourceContext(
        origin="synthetic manifest test",
        release="synthetic-v1",
        serializer="native",
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        synthetic=True,
        instrument="WXT",
    )
    resolver = MetadataResolver(
        files("ep_mcp.services").joinpath("data/scientific_defaults.yaml")
    )
    source = SourceObservation(
        id="SIM-MANIFEST", obs_id=SELECTOR["obs_id"], detnam="CMOS1", version="01"
    )
    return normalize(source, context, resolver).model_dump(mode="json")


def test_both_mcp_tools_read_only_manifest_pages(monkeypatch):
    requests = []

    def respond(request):
        requests.append((request.method, request.url.path, dict(request.url.params)))
        assert request.method == "GET" and request.url.path == MANIFEST_PATH
        assert {"tdic-token", "authorization", "cookie"}.isdisjoint(request.headers)
        continuation = request.url.params.get("cursor")
        assert continuation in (None, "next-manifest")
        product_id = "synthetic-pha-2" if continuation else "synthetic-pha"
        metadata = (
            {}
            if continuation
            else {
                "checksum": "ab" * 16,
                "size_bytes": 2880,
                "archive_version": "synthetic-v2",
            }
        )
        return httpx.Response(
            200,
            headers={"Set-Cookie": "session=ignore"},
            json={
                "access_scope": "public",
                "items": [
                    SELECTOR
                    | metadata
                    | {
                        "filename": f"{product_id}.pha",
                        "product_id": product_id,
                        "content_url": f"/ep/api/science/products/{product_id}/content",
                        "mime_type": "application/fits",
                    }
                ],
                "page": {
                    "returned_count": 1,
                    "has_more": continuation is None,
                    "next_cursor": "next-manifest" if continuation is None else None,
                },
                "result_complete": continuation is not None,
            },
        )

    def mock_provider(**_):
        return LiveEPManifestProvider(
            transport=httpx.MockTransport(respond),
            policy=HttpPolicy(interval_seconds=0, retries=0),
        )

    monkeypatch.setattr("ep_mcp.server.LiveEPManifestProvider", mock_provider)

    async def run():
        async with (
            open_server(ServerConfig(ep_product_mode="live")) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            tool = next(
                tool for tool in (await client.list_tools()).tools if tool.name == TOOL
            )
            assert tool.annotations and tool.annotations.readOnlyHint
            level_description = tool.inputSchema["properties"]["level"]["description"]
            assert "FXT level 1 includes EVT (event lists)" in level_description
            assert "FXT level 2 includes PDS (power spectra)" in level_description
            assert "FXT level 3 includes LC (light curves), IMG (images)" in level_description
            assert "PHA (energy spectra)" in level_description
            assert tool.outputSchema is not None
            check = Draft202012Validator(tool.outputSchema)
            partial = await client.call_tool(
                TOOL, {"obs_id": SELECTOR["obs_id"], "product_type": "PHA"}
            )
            check.validate(partial.structuredContent)
            assert partial.structuredContent["result"]["missing_selectors"] == [
                "instrument",
                "level",
                "detnam",
                "version",
            ]
            assert partial.structuredContent["status"] == "partial" and not requests

            obs_only = await client.call_tool(TOOL, {"obs_id": SELECTOR["obs_id"]})
            check.validate(obs_only.structuredContent)
            assert obs_only.structuredContent["status"] == "partial"
            guidance = obs_only.structuredContent["result"]
            assert guidance["missing_selectors"] == [
                "instrument", "level", "detnam", "version", "product_type",
            ]
            assert "FXTA or FXTB" in guidance["detail"]
            assert "HLver" in guidance["detail"]
            assert "FXT level 2 supports" in guidance["detail"]
            assert "PDS (power spectrum)" in guidance["detail"]
            assert "WXT level 3 supports" in guidance["detail"]

            fxt = await client.call_tool(
                TOOL, {"obs_id": "06800001704", "instrument": "FXT", "level": 3}
            )
            check.validate(fxt.structuredContent)
            guidance = fxt.structuredContent["result"]
            assert guidance["missing_selectors"] == ["detnam", "version", "product_type"]
            assert "LC (light curve)" in guidance["detail"]
            assert "FXT level 2 supports" not in guidance["detail"]
            assert "WXT level 3 supports" not in guidance["detail"]
            assert not requests

            query = SELECTOR | {"page_size": 1}
            first = (await client.call_tool(TOOL, query)).structuredContent
            check.validate(first)
            assert first["status"] == "partial" and first["synthetic"]
            page = first["result"]["manifest"]
            row = page["items"][0]
            assert row["obs_id"] == "00000000001" and page["access_scope"] == "public"
            assert row["version"] == "01" and row["archive_version"] == "synthetic-v2"
            assert row["filename"] == "synthetic-pha.pha" and row["size_bytes"] == 2880
            assert row["checksum"] == "ab" * 16 and row["citation_url"] is None
            assert row["content_url"] == CONTENT
            assert row["download_url"] == "https://ep.bao.ac.cn" + CONTENT

            reply = await client.call_tool(
                "validate_ep_measurements",
                {"observation": synthetic_observation(), "product_manifest": query},
            )
            uri = AnyUrl(reply.structuredContent["details"]["uri"])
            (resource,) = (await client.read_resource(uri)).contents
            report = EPMeasurementValidationReport.model_validate_json(resource.text)
            assert report.findings["product_manifest"].status == "validated"
            assert report.product_manifest and report.product_manifest.synthetic
            assert report.product_manifest.manifest.model_dump(mode="json") == page
            assert (
                report.product_manifest.provenance.response_sha256
                == first["result"]["provenance"]["response_sha256"]
            )

            bad = await client.call_tool(
                "validate_ep_measurements",
                {
                    "observation": synthetic_observation(),
                    "product_manifest": query | {"obs_id": "00000000002"},
                },
            )
            (resource,) = (
                await client.read_resource(
                    AnyUrl(bad.structuredContent["details"]["uri"])
                )
            ).contents
            mismatch = EPMeasurementValidationReport.model_validate_json(resource.text)
            assert mismatch.findings["product_manifest"].status == "inconsistent"
            assert mismatch.product_manifest is None and len(requests) == 2

            next_page = (
                await client.call_tool(
                    TOOL, query | {"cursor": page["page"]["next_cursor"]}
                )
            ).structuredContent
            assert next_page["status"] == "ok"
            final = next_page["result"]["manifest"]
            assert final["result_complete"]
            assert (
                final["items"][0]["checksum"] is final["items"][0]["size_bytes"] is None
            )
            assert final["items"][0]["archive_version"] is None

    asyncio.run(run())
    params = {
        "level": "3",
        "detnam": "CMOS01",
        "version": "01",
        "product_type": "PHA",
        "page_size": "1",
    }
    assert requests == [
        ("GET", MANIFEST_PATH, params),
        ("GET", MANIFEST_PATH, params),
        ("GET", MANIFEST_PATH, params | {"cursor": "next-manifest"}),
    ]


@pytest.mark.skipif(
    os.getenv("EP_PRODUCT_LIVE") != "1", reason="requires opt-in EP manifest GET"
)
@pytest.mark.parametrize(
    "obs_id,level,kind",
    [("06800001353", 3, k) for k in ("LC", "IMG", "PHA")]
    + [("06800001704", 3, k) for k in ("LC", "IMG", "ARF", "RMF")]
    + [("06800001704", 2, "PDS")],
)
def test_live_anonymous_manifest(obs_id, level, kind):
    query = {
        "instrument": "FXT",
        "obs_id": obs_id,
        "level": level,
        "detnam": "FXTA",
        "version": "01",
        "product_type": kind,
        "page_size": 2,
    }

    async def run():
        async with (
            open_server(ServerConfig(ep_product_mode="live", ep_timeout=15)) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await client.call_tool(TOOL, query)
        payload = reply.structuredContent
        assert payload is not None and not payload["synthetic"]
        lookup = payload["result"]
        assert lookup["upstream_status"] == 200 and lookup["source"] == "live"
        manifest = lookup["manifest"]
        assert manifest["access_scope"] == "public" and manifest["items"]
        for item in manifest["items"]:
            assert item["product_type"] == kind and item["level"] == level
            assert item["obs_id"] == query["obs_id"] and item["citation_url"] is None
            assert item["download_url"] == (
                f"https://ep.bao.ac.cn/ep/api/science/products/{item['product_id']}/content"
            )
        print(
            f"GET {PRODUCTS_PATH.format(**query)} anonymous/public FXT L{level} {kind} "
            f"HTTP 200 rows={len(manifest['items'])}"
        )

    asyncio.run(run())

def test_inventory_reads_captured_pages_by_name_and_obs_id():
    from ep_mcp.adapters.ep_manifest import OfflineEPManifestProvider
    from ep_mcp.models.observation import Observation
    from ep_mcp.services.data_inventory import InventoryQuery, inventory
    from ep_mcp.services.product_manifest import ProductManifestService

    service = ProductManifestService(OfflineEPManifestProvider(fixture=True))
    observation = Observation.model_validate(synthetic_observation())
    observation.identity.ep_name = "Synthetic Target"
    for query in (InventoryQuery(target_name="synthetic target"),
                  InventoryQuery(obs_id=SELECTOR["obs_id"])):
        result = asyncio.run(inventory(query, service, [observation]))
        assert result.obs_ids == [SELECTOR["obs_id"]]
        assert any(row.synthetic and row.manifest and row.manifest.items
                   for row in result.selections)
        table, = result.tables
        assert (table.obs_id, table.instrument, table.detnam, table.version) == (
            SELECTOR["obs_id"], "WXT", "CMOS01", "01"
        )
        assert table.model_dump()["markdown"].splitlines()[-1] == (
            "| PHA | L3 | synthetic.pha | 2,880 B |"
        )
        assert table.rows[0].size_bytes == 2880
