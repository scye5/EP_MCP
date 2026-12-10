import asyncio
import json

import httpx
import pytest

from ep_mcp.adapters.ep_manifest import (
    LiveEPManifestProvider,
    OfflineEPManifestProvider,
)
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.models.ep_api import ProductReferenceQuery
from ep_mcp.services.product_manifest import ProductManifestService

SELECTOR = {
    "instrument": "WXT",
    "obs_id": "00000000001",
    "level": 3,
    "detnam": "CMOS01",
    "version": "01",
    "product_type": "PHA",
}
PAGE = {
    "access_scope": "public",
    "result_complete": True,
    "page": {"returned_count": 0, "has_more": False, "next_cursor": None},
    "items": [],
}
POLICY = HttpPolicy(interval_seconds=0, retries=0)


@pytest.mark.parametrize("value", ["6800000796", 6800000796, "06800000796"])
def test_manifest_excel_obsid(value):
    assert ProductReferenceQuery.model_validate(SELECTOR | {"obs_id": value}).obs_id == "06800000796"


@pytest.mark.parametrize(
    ("instrument", "level", "detnam", "product_type"),
    [
        ("FXT", 1, "FXTA", "EVT"),
        ("FXT", 2, "FXTB", "PDS"),
        ("FXT", 3, "FXTA", "PHA"),
        ("WXT", 3, "CMOS01", "CAT"),
        ("WXT", 3, "CMOS3", "LC"),
    ],
)
def test_documented_manifest_selectors(instrument, level, detnam, product_type):
    query = ProductReferenceQuery.model_validate(
        SELECTOR
        | {
            "instrument": instrument,
            "level": level,
            "detnam": detnam,
            "product_type": product_type,
        }
    )

    def respond(request):
        assert (
            request.url.path
            == f"/ep/api/science/observations/{instrument}/00000000001/products"
        )
        assert dict(request.url.params) == {
            "level": str(level),
            "detnam": detnam,
            "version": "01",
            "product_type": product_type,
            "page_size": "20",
        }
        return httpx.Response(200, json=PAGE)

    async def run():
        async with LiveEPManifestProvider(
            transport=httpx.MockTransport(respond), policy=POLICY
        ) as provider:
            result = await ProductManifestService(provider).lookup(query)
            assert result.status == "ok" and result.manifest is not None
            assert (
                not result.manifest.items
                and result.manifest.result_complete
                and result.synthetic
            )

    asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "access_denied"),
        (403, "access_denied"),
        (404, "not_found_or_inaccessible"),
        (409, "stale_cursor"),
        (413, "selection_too_large"),
        (422, "invalid_selector"),
        (502, "unavailable"),
        (302, "unavailable"),
    ],
)
def test_manifest_http_status_is_distinct_from_empty(status, expected):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            status, headers={"Location": "https://example.invalid"}, text="untrusted"
        )

    async def run():
        async with LiveEPManifestProvider(
            transport=httpx.MockTransport(respond), policy=POLICY
        ) as provider:
            return await ProductManifestService(provider).lookup(
                ProductReferenceQuery.model_validate(SELECTOR)
            )

    result = asyncio.run(run())
    assert (
        result.status == expected
        and result.upstream_status == status
        and result.manifest is None
    )
    assert result.truncated == (status == 413)
    assert "untrusted" not in result.model_dump_json() and len(requests) == 1


@pytest.mark.parametrize(
    ("change", "page_change"),
    [
        ({"content_url": "https://example.invalid/file"}, {}),
        ({"checksum": "abc"}, {}),
        ({"obs_id": "00000000002"}, {}),
        ({}, {"access_scope": "authorized"}),
    ],
)
def test_rejects_conflicting_manifest_metadata_and_never_opens_content(
    change, page_change
):
    def respond(request):
        assert request.method == "GET" and request.url.path.endswith(
            "/observations/WXT/00000000001/products"
        )
        return httpx.Response(
            200,
            json=PAGE
            | {
                "page": {"returned_count": 1, "has_more": False},
                "items": [
                    SELECTOR
                    | {
                        "product_id": "synthetic-id",
                        "filename": "synthetic.pha",
                        "mime_type": "application/fits",
                        "content_url": "/ep/api/science/products/synthetic-id/content",
                    }
                    | change
                ],
            }
            | page_change,
        )

    async def run():
        async with LiveEPManifestProvider(
            transport=httpx.MockTransport(respond), policy=POLICY
        ) as provider:
            return await ProductManifestService(provider).lookup(
                ProductReferenceQuery.model_validate(SELECTOR)
            )

    result = asyncio.run(run())
    assert result.status == "invalid_response" and result.manifest is None


def test_offline_manifest_replays_exact_pages_and_does_not_resolve_missing_selectors(
    tmp_path,
):
    async def run():
        query = ProductReferenceQuery.model_validate(SELECTOR)
        fixture = ProductManifestService(OfflineEPManifestProvider(fixture=True))
        captured = await fixture.lookup(query)
        assert captured.manifest is not None and captured.synthetic
        export = tmp_path / "manifest.json"
        export.write_text(
            json.dumps(
                {
                    "synthetic": True,
                    "captured_at": "2026-01-01T00:00:00Z",
                    "entries": [
                        {
                            "query": SELECTOR,
                            "response": captured.manifest.model_dump(mode="json"),
                        }
                    ],
                }
            )
        )
        offline = ProductManifestService(OfflineEPManifestProvider(export))
        replay = await offline.lookup(query)
        assert (
            replay.source == "offline"
            and replay.synthetic
            and replay.manifest == captured.manifest
        )
        assert replay.provenance and replay.provenance.response_sha256
        missing = await offline.lookup(query.model_copy(update={"version": None}))
        assert missing.status == "missing_selectors" and missing.missing_selectors == [
            "version"
        ]
        absent = await offline.lookup(
            query.model_copy(update={"cursor": "not-captured"})
        )
        assert absent.status == "not_captured"
        unsupported = await offline.lookup(query.model_copy(update={"level": 1}))
        assert unsupported.status == "invalid_selector"

    asyncio.run(run())
