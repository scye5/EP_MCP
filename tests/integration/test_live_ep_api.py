"""Opt-in verification of authorized TDIC snapshots and processed product metadata."""

import asyncio
import os
from datetime import datetime
from importlib.resources import files

import pytest
from pydantic import SecretStr

from ep_mcp.adapters.ep import EPProvider
from ep_mcp.adapters.live_ep import LiveEPProvider
from ep_mcp.models.ep_api import CandidateQuery, LightCurveQuery, ScienceProductQuery
from ep_mcp.models.observation import Observation
from ep_mcp.services.metadata import MetadataResolver

pytestmark = pytest.mark.skipif(
    os.getenv("EP_TDIC_LIVE") != "1", reason="requires opt-in TDIC access"
)


def authorized_provider() -> LiveEPProvider:
    keys = ("EP_TDIC_TOKEN", "EP_LIVE_START_TIME", "EP_LIVE_END_TIME")
    if any(not os.getenv(key) for key in keys):
        pytest.skip(
            "requires an authorized EP_TDIC_TOKEN and an explicit candidate window"
        )
    query = CandidateQuery(
        start=datetime.fromisoformat(os.environ["EP_LIVE_START_TIME"]),
        end=datetime.fromisoformat(os.environ["EP_LIVE_END_TIME"]),
    )
    resolver = MetadataResolver(
        files("ep_mcp.services").joinpath("data/scientific_defaults.yaml")
    )
    return LiveEPProvider(resolver, query, SecretStr(os.environ["EP_TDIC_TOKEN"]))


def test_authorized_listing_and_local_id_lookup():
    async def run():
        async with authorized_provider() as live:
            ep: EPProvider = live
            selected = os.getenv("EP_LIVE_EXPECTED_ID")
            records = list(ep.list_candidates())
            assert records, (
                "TDIC returned an empty window. Supply an authorized window containing detections."
            )
            start = datetime.fromisoformat(os.environ["EP_LIVE_START_TIME"])
            end = datetime.fromisoformat(os.environ["EP_LIVE_END_TIME"])
            assert all(
                row.timing.obs_time is None or start < row.timing.obs_time < end
                for row in records
            ), "TDIC returned a detection outside the observation-start interval."
            if selected is None:
                selected = next(
                    (
                        row.identity.id
                        for row in records
                        if row.identity.id and not row.provenance.quarantined
                    ),
                    None,
                )
            assert selected, "The window returned no usable SO ID."
            detail = ep.get_candidate(selected)
            assert detail is not None, (
                "The selected SO ID is outside the current snapshot."
            )
            assert (
                detail.identity.id == selected
                and not detail.provenance.context.synthetic
            )
            assert (
                detail.provenance.api is not None
                and detail.provenance.api.response_sha256
            )
            assert detail.provenance.context.serializer == "NotebookQuickToolSO"
            assert Observation.model_validate_json(detail.model_dump_json()) == detail
            assert detail.metadata["flux_statistic"].value is None

    asyncio.run(run())


def test_authorized_wxt_observation_version_navigation():
    async def run():
        async with authorized_provider() as live:
            candidate_id = os.getenv("EP_LIVE_EXPECTED_ID")
            if not candidate_id:
                pytest.skip(
                    "set EP_LIVE_EXPECTED_ID to a WXT detection with observation and CMOS metadata"
                )
            candidate = live.get_candidate(candidate_id)
            assert (
                candidate is not None
                and candidate.identity.obs_id
                and candidate.pipeline.detnam
            )
            result = await live.get_observation_versions(
                candidate.identity.obs_id, candidate.pipeline.detnam
            )
            assert result is not None, "The observation/CMOS lookup returned 404."
            assert result.metadata.all_versions
            assert result.provenance.response_sha256

    asyncio.run(run())


def test_authorized_processed_light_curve_metadata():
    async def run():
        async with authorized_provider() as live:
            keys = (
                "EP_LIVE_LC_INSTRUMENT",
                "EP_LIVE_LC_OBS_ID",
                "EP_LIVE_LC_DETNAM",
                "EP_LIVE_LC_VERSION",
            )
            if any(not os.getenv(key) for key in keys):
                pytest.skip(
                    "set the four EP_LIVE_LC_* variables to a permitted light-curve selector"
                )
            query = LightCurveQuery.model_validate(
                {
                    "instrument": os.environ[keys[0]],
                    "obs_id": os.environ[keys[1]],
                    "detnam": os.environ[keys[2]],
                    "version": os.environ[keys[3]],
                    "page_size": 1,
                }
            )
            result = await live.list_light_curve_products(query)
            assert result.metadata.items, (
                "The authorized product inventory returned no light-curve metadata."
            )
            assert result.provenance.response_sha256
            if result.metadata.page.has_more:
                next_page = await live.list_light_curve_products(
                    query.model_copy(
                        update={"cursor": result.metadata.page.next_cursor}
                    )
                )
                assert next_page.metadata.items and next_page.provenance.response_sha256

    asyncio.run(run())


def test_authorized_so_gif_preview():
    async def run():
        candidate_id = os.getenv("EP_LIVE_EXPECTED_ID")
        if not candidate_id:
            pytest.skip(
                "set EP_LIVE_EXPECTED_ID to a permitted WXT SO with a quick-look image"
            )
        async with authorized_provider() as live:
            refs = live.list_so_product_references(candidate_id)
            image = next(ref for ref in refs if ref.field == "image_url")
            assert image.retrieval_status == "reference_only"
            result = await live.get_quicklook_content(candidate_id, "image_url")
            assert result.record.retrieval_status == "retrieved", (
                f"Quick-look status {result.record.retrieval_status}, failure {result.record.failure}"
            )
            assert result.record.file_format == "GIF" and result.data
            assert (
                result.record.content_provenance
                and result.record.content_provenance.response_sha256
            )

    asyncio.run(run())


def test_authorized_wxt_science_product_content():
    async def run():
        candidate_id = os.getenv("EP_LIVE_EXPECTED_ID")
        product_type = os.getenv("EP_LIVE_WXT_PRODUCT_TYPE")
        if not candidate_id or not product_type:
            pytest.skip(
                "set EP_LIVE_EXPECTED_ID and EP_LIVE_WXT_PRODUCT_TYPE to a permitted WXT product"
            )
        async with authorized_provider() as live:
            row = live.get_candidate(candidate_id)
            assert row is not None and row.identity.obs_id and row.pipeline.version
            detnam = row.pipeline.detnam
            assert detnam and detnam.startswith("CMOS")
            query = ScienceProductQuery.model_validate(
                {
                    "instrument": "WXT",
                    "obs_id": row.identity.obs_id,
                    "detnam": f"CMOS{int(detnam[4:]):02d}",
                    "version": row.pipeline.version,
                    "product_type": product_type,
                }
            )
            inventory = await live.list_science_products(query)
            assert inventory.metadata.items, (
                "TDIC returned no matching WXT product metadata."
            )
            item = inventory.metadata.items[0]
            metadata = await live.get_science_product_metadata(
                candidate_id, item.product_id
            )
            assert metadata.retrieval_status == "metadata_available"
            result = await live.get_science_product_content(
                candidate_id, item.product_id
            )
            assert result.record.retrieval_status == "retrieved", (
                f"WXT product status {result.record.retrieval_status}, failure {result.record.failure}"
            )
            assert (
                result.data and result.record.file_format and result.record.content_type
            )
            assert (
                result.record.content_provenance
                and result.record.content_provenance.response_sha256
            )

    asyncio.run(run())
