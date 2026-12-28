"""Authorized level-3 manifests and on-demand numerical FITS samples."""

import asyncio
import hashlib

from ep_mcp.adapters.live_ep import (
    AuthenticatedTDIC,
    LiveEPError,
    _evidence,
    _product_format,
    _validate,
)
from ep_mcp.models.ep_api import (
    ManifestProduct,
    ProductManifestQuery,
    ScienceProductPage,
)
from ep_mcp.models.tdic import ProcessedProduct, ProductMetadataQuery, TDICRead
from ep_mcp.services.product_manifest import (
    PRODUCT_PATH,
    ProductManifestError,
    read_product_manifest,
    valid_manifest_reference,
)
from ep_mcp.services.tdic_fits import table_page
from ep_mcp.services.tdic_response import response_summary


async def read_product_metadata(
    provider: AuthenticatedTDIC, query: ProductMetadataQuery
) -> TDICRead:
    """Resolve a controlled ID and let TDIC recheck the current archive permissions."""
    path = PRODUCT_PATH.format(product_id=query.product_id)
    raw, evidence = await provider._read(path)
    item = _validate(ManifestProduct, raw, "Invalid controlled product metadata.")
    if item.product_id != query.product_id or not valid_manifest_reference(item):
        raise LiveEPError(
            "invalid_response", "Controlled product metadata conflicts with its ID."
        )
    # ProductManifestQuery also validates detector and product type for this instrument.
    try:
        ProductManifestQuery(
            instrument=item.instrument,
            obs_id=item.obs_id,
            detnam=item.detnam,
            version=item.version,
            level=item.level,
            product_type=item.product_type,
        )
    except ValueError:
        raise LiveEPError(
            "invalid_response", "Invalid processed archive selector."
        ) from None
    evidence.record_id = item.product_id
    evidence.revision = item.archive_version
    return TDICRead(
        query=query,
        provenance=evidence,
        synthetic=provider.synthetic,
        native={
            "data": [
                item.model_dump(mode="json", include=set(type(item).model_fields))
            ],
            "association": "observation_detector_version_only",
        },
    )


async def read_archive(
    provider: AuthenticatedTDIC, query: ProcessedProduct
) -> TDICRead:
    """Bind a selected product ID to this session's freshly checked manifest page."""
    try:
        manifest = await read_product_manifest(
            query, provider._read, ScienceProductPage
        )
    except ProductManifestError as exc:
        raise LiveEPError("invalid_response", str(exc)) from None
    page = manifest.metadata
    result = TDICRead(
        query=query,
        provenance=manifest.provenance,
        synthetic=provider.synthetic,
        native={
            "data": [
                item.model_dump(mode="json", include=set(type(item).model_fields))
                for item in page.items
            ],
            "access_scope": page.access_scope,
            "next_cursor": page.page.next_cursor,
            "association": "observation_detector_version_only",
        },
    )
    if query.product_id is None:
        return result
    matches = [item for item in page.items if item.product_id == query.product_id]
    if len(matches) != 1:
        raise LiveEPError(
            "not_found", "Choose a unique product_id on this manifest page."
        )
    item = matches[0]
    if item.size_bytes is not None and item.size_bytes > provider._policy.max_bytes:
        raise LiveEPError("oversize", "Processed file exceeds the response budget.")
    path = PRODUCT_PATH.format(product_id=item.product_id) + "/content"
    response = await provider._request(
        path, accept="application/fits, application/octet-stream"
    )
    body = response.body
    if (
        _product_format(response) != "FITS"
        or item.size_bytes is not None
        and item.size_bytes != len(body)
        or item.checksum
        and hashlib.md5(body, usedforsecurity=False).hexdigest()
        != item.checksum.lower()
    ):
        raise LiveEPError(
            "invalid_response", "Processed FITS format, size or checksum mismatch."
        )
    try:
        if query.product_type in ("ARF", "RMF"):
            result.native["response"] = await asyncio.to_thread(
                response_summary, body, query
            )
        else:
            result.native["table"] = await asyncio.to_thread(table_page, body, query)
    except Exception:
        raise LiveEPError(
            "invalid_response", "Unsupported or inconsistent FITS table."
        ) from None
    result.content_provenance = _evidence(path, None, body, "controlled level-3 FITS")
    result.content_provenance.record_id = item.product_id
    result.content_provenance.revision = item.archive_version
    return result
