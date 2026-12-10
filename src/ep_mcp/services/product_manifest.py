"""Request and validate exact EP product manifests without opening content links."""

import re
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar

from pydantic import JsonValue, ValidationError

from ep_mcp.models import Provenance
from ep_mcp.models.ep_api import (
    PRODUCT_TYPES_BY_SELECTION,
    EPMetadataRead,
    LightCurvePage,
    ManifestProduct,
    ManifestSource,
    ManifestStatus,
    ProductManifestLookup,
    ProductManifestQuery,
    ProductReferenceQuery,
    PublicProductManifestPage,
    ScienceProductPage,
)
from ep_mcp.services.ep_products import TDIC_ORIGIN

PRODUCTS_PATH = "/ep/api/science/observations/{instrument}/{obs_id}/products"
PRODUCT_PATH = "/ep/api/science/products/{product_id}"
ManifestJSONReader = Callable[
    [str, dict[str, str]], Awaitable[tuple[JsonValue, Provenance]]
]
Page = TypeVar("Page", PublicProductManifestPage, ScienceProductPage, LightCurvePage)

PRODUCT_DESCRIPTIONS = {
    "ARF": "effective area response",
    "BKLC": "background light curve",
    "BKPHA": "background spectrum",
    "CAT": "source catalog",
    "EVT": "event list",
    "EXPO": "exposure map",
    "EXPOPNG": "exposure map preview",
    "GTI": "good time intervals",
    "IMG": "image",
    "IMGPNG": "image preview",
    "LC": "light curve",
    "LCPNG": "light curve preview",
    "NOVIGNEXPO": "exposure map without vignetting correction",
    "PDS": "power spectrum",
    "PDSPNG": "power spectrum preview",
    "PHA": "energy spectrum",
    "PHAPNG": "spectrum preview",
    "RMF": "redistribution matrix",
}


def _missing_selector_detail(query: ProductReferenceQuery, missing: list[str]) -> str:
    lines = ["Ask the user for the missing selectors (" + ", ".join(missing) + ")."]
    if "instrument" in missing:
        lines.append("instrument is the EP payload (FXT or WXT).")
    if "detnam" in missing:
        detectors = {
            "FXT": "FXTA or FXTB",
            "WXT": "the exact CMOSnn name",
        }
        options = (
            detectors[query.instrument]
            if query.instrument
            else "FXTA or FXTB for FXT, or the exact CMOSnn name for WXT"
        )
        lines.append(f"detnam is the detector ({options}).")
    if "version" in missing:
        lines.append(
            "version is the exact selection version for this observation and detector "
            "(HLver for FXT). For example, use '01' if confirmed. Preserve leading zeros. "
            "Available versions cannot be discovered from ObsID alone via the public manifest."
        )
    if "level" in missing or "product_type" in missing:
        lines.append(
            "level is the archive product level. product_type is the short product code. "
            "The API accepts the following combinations. Availability for this observation "
            "depends on the selected detector, version, and public release."
        )
        for (instrument, level), product_types in PRODUCT_TYPES_BY_SELECTION.items():
            if query.instrument not in (None, instrument) or query.level not in (None, level):
                continue
            options = ", ".join(
                f"{code} ({PRODUCT_DESCRIPTIONS[code]})" for code in sorted(product_types)
            )
            lines.append(f"{instrument} level {level} supports {options}.")
    return "\n".join(lines)


class ProductManifestError(RuntimeError):
    """Safe manifest failure with no upstream body or request credentials."""

    def __init__(
        self,
        status: ManifestStatus,
        detail: str,
        *,
        upstream_status: int | None = None,
        truncated: bool = False,
        retryable: bool | None = None,
    ):
        super().__init__(detail)
        self.status = status
        self.upstream_status = upstream_status
        self.truncated = truncated
        self.retryable = retryable


def manifest_request(query: ProductManifestQuery) -> tuple[str, dict[str, str]]:
    path = PRODUCTS_PATH.format(instrument=query.instrument, obs_id=query.obs_id)
    parameters = {
        "level": str(query.level),
        "detnam": query.detnam,
        "version": query.version,
        "product_type": query.product_type,
        "page_size": str(query.page_size),
    }
    if query.cursor is not None:
        parameters["cursor"] = query.cursor
    return path, parameters


def valid_manifest_reference(row: ManifestProduct) -> bool:
    if not re.fullmatch(
        r"[A-Za-z0-9._~-]{1,2048}", row.product_id
    ) or row.product_id in (".", ".."):
        return False
    path = PRODUCT_PATH.format(product_id=row.product_id) + "/content"
    return (
        row.content_url in (path, TDIC_ORIGIN + path)
        and row.filename not in (".", "..")
        and row.filename.isprintable()
        and not any(char in row.filename for char in "/\\")
        and (
            row.checksum is None
            or re.fullmatch(r"[A-Fa-f0-9]{32}", row.checksum) is not None
        )
    )


def validate_manifest_page(
    query: ProductManifestQuery,
    page: PublicProductManifestPage | ScienceProductPage | LightCurvePage,
) -> None:
    selector = (
        query.instrument,
        query.obs_id,
        query.level,
        query.detnam,
        query.version,
        query.product_type,
    )
    if (
        len(page.items) > query.page_size
        or (page.page.next_cursor is not None and page.page.next_cursor == query.cursor)
        or any(
            (
                row.instrument,
                row.obs_id,
                row.level,
                row.detnam,
                row.version,
                row.product_type,
            )
            != selector
            or not valid_manifest_reference(row)
            for row in page.items
        )
    ):
        raise ProductManifestError(
            "invalid_response",
            "EP returned a conflicting manifest selector, reference or cursor.",
        )


async def read_product_manifest(
    query: ProductManifestQuery, read_json: ManifestJSONReader, page_model: type[Page]
) -> EPMetadataRead[Page]:
    """Read one page through either the anonymous or existing authenticated client."""
    path, parameters = manifest_request(query)
    body, evidence = await read_json(path, parameters)
    try:
        page = page_model.model_validate(body, strict=True)
    except ValidationError:
        raise ProductManifestError(
            "invalid_response", "EP returned malformed product manifest metadata."
        ) from None
    validate_manifest_page(query, page)
    evidence.record_id = query.obs_id
    evidence.revision = query.version
    return EPMetadataRead(metadata=page, provenance=evidence)


class ProductManifestProvider(Protocol):
    @property
    def source(self) -> ManifestSource: ...

    @property
    def synthetic(self) -> bool: ...

    async def read_manifest(
        self, query: ProductManifestQuery
    ) -> EPMetadataRead[PublicProductManifestPage] | None: ...


class ProductManifestService:
    """Serve identical public manifest lookups to standalone and vetting tools."""

    def __init__(self, provider: ProductManifestProvider):
        self.provider = provider

    async def lookup(self, query: ProductReferenceQuery) -> ProductManifestLookup:
        result = ProductManifestLookup(
            query=query,
            source=self.provider.source,
            synthetic=self.provider.synthetic,
            status="ok",
        )
        missing = query.missing_selectors()
        if missing:
            result.status = "missing_selectors"
            result.missing_selectors = missing
            result.detail = _missing_selector_detail(query, missing)
            return result
        try:
            selection = ProductManifestQuery.model_validate(
                query.model_dump(), strict=True
            )
        except ValidationError as exc:
            result.status = "invalid_selector"
            result.detail = exc.errors(include_input=False, include_context=False)[0][
                "msg"
            ]
            return result
        try:
            page = await self.provider.read_manifest(selection)
        except ProductManifestError as exc:
            result.status = exc.status
            result.upstream_status = exc.upstream_status
            result.retryable = exc.retryable
            result.truncated = exc.truncated
            result.detail = str(exc)
            return result
        if page is None:
            result.status = "not_captured"
            result.detail = "This exact manifest query and page are absent from the configured export."
            return result
        result.manifest = page.metadata
        for item in result.manifest.items:
            item.download_url = (
                TDIC_ORIGIN + item.content_url
                if item.content_url.startswith("/")
                else item.content_url
            )
        result.provenance = page.provenance
        result.upstream_status = 200 if self.provider.source == "live" else None
        return result
