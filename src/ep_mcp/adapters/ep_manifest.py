"""Anonymous EP product manifests and their credential-free replay."""

import hashlib
from datetime import UTC, datetime
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Self
from urllib.parse import urlencode

import httpx
from pydantic import AwareDatetime, JsonValue, TypeAdapter

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Provenance, Record
from ep_mcp.models.ep_api import (
    EPMetadataRead,
    ManifestSource,
    ManifestStatus,
    ProductManifestQuery,
    PublicProductManifestPage,
)
from ep_mcp.services.ep_products import TDIC_ORIGIN
from ep_mcp.services.product_manifest import (
    ProductManifestError,
    manifest_request,
    read_product_manifest,
    validate_manifest_page,
)

JSON = TypeAdapter(JsonValue)
MAX_EXPORT_BYTES = 8_000_000
HTTP_ERRORS: dict[int, tuple[ManifestStatus, str]] = {
    400: ("invalid_selector", "EP rejected the manifest selector or cursor."),
    401: ("access_denied", "EP denied the anonymous manifest request."),
    403: ("access_denied", "EP denied the anonymous manifest request."),
    404: (
        "not_found_or_inaccessible",
        "EP reported the selection missing or inaccessible.",
    ),
    409: (
        "stale_cursor",
        "The EP archive selection changed. Restart from the first page.",
    ),
    413: (
        "selection_too_large",
        "The EP archive selection exceeded the manifest limit.",
    ),
    422: ("invalid_selector", "EP rejected the manifest selector or cursor."),
}


def _provenance(
    path: str, params: dict[str, str], body: bytes, when: datetime, method: str
) -> Provenance:
    url = TDIC_ORIGIN + path
    response_hash = hashlib.sha256(body).hexdigest()
    return Provenance(
        evidence_id="sha256:" + response_hash,
        provider="EP TDIC",
        record_id=path,
        source_url=url,
        retrieved_at=when,
        field_locator="/",
        extraction_method=method,
        request_sha256=hashlib.sha256(
            f"GET {url}?{urlencode(params)}".encode()
        ).hexdigest(),
        response_sha256=response_hash,
    )


class LiveEPManifestProvider:
    source: ManifestSource = "live"

    def __init__(
        self,
        *,
        timeout: float = 25,
        transport: httpx.AsyncBaseTransport | None = None,
        policy: HttpPolicy | None = None,
    ):
        self.synthetic = isinstance(transport, httpx.MockTransport)
        self._http = ArchiveHTTP(
            TDIC_ORIGIN,
            policy or HttpPolicy(total_seconds=timeout, max_bytes=512_000, retries=1),
            transport=transport,
            accept_cookies=False,
            trust_env=False,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._http.__aexit__(*args)

    async def read_manifest(
        self, query: ProductManifestQuery
    ) -> EPMetadataRead[PublicProductManifestPage]:
        return await read_product_manifest(
            query, self._read_json, PublicProductManifestPage
        )

    async def _read_json(
        self, path: str, params: dict[str, str]
    ) -> tuple[JsonValue, Provenance]:
        try:
            response = await self._http.get_response(
                path, params, headers={"Accept": "application/json"}
            )
        except ArchiveHTTPError as exc:
            status, detail = HTTP_ERRORS.get(
                exc.status or 0,
                ("unavailable", "EP product manifest could not be retrieved."),
            )
            raise ProductManifestError(
                status,
                detail,
                upstream_status=exc.status,
                retryable=exc.retryable,
                truncated=exc.status == 413 or exc.kind == "oversize",
            ) from None
        try:
            if response.status != 200 or response.content_type != "application/json":
                raise ValueError("Expected EP manifest JSON.")
            body = JSON.validate_json(response.body, strict=True)
        except ValueError:
            raise ProductManifestError(
                "invalid_response",
                "EP returned an unexpected product manifest response.",
                upstream_status=response.status,
            ) from None
        return body, _provenance(
            path,
            params,
            response.body,
            datetime.now(UTC),
            "TDIC API 0.1.0 manifest GET",
        )


class ManifestCapture(Record):
    query: ProductManifestQuery
    response: PublicProductManifestPage


class ManifestExport(Record):
    synthetic: bool
    captured_at: AwareDatetime
    entries: list[ManifestCapture]


class OfflineEPManifestProvider:
    def __init__(
        self, path: Path | Traversable | None = None, *, fixture: bool = False
    ):
        self.source: ManifestSource = "fixture" if fixture else "offline"
        self.synthetic = fixture
        self._pages: dict[str, EPMetadataRead[PublicProductManifestPage]] = {}
        if fixture:
            path = files("ep_mcp.adapters").joinpath("data/synthetic_manifests.json")
        if path is None:
            return
        with path.open("rb") as handle:
            data = handle.read(MAX_EXPORT_BYTES + 1)
        if len(data) > MAX_EXPORT_BYTES:
            raise ValueError("EP manifest export exceeds the size limit.")
        export = ManifestExport.model_validate_json(data, strict=True)
        if fixture and not export.synthetic:
            raise ValueError("The EP manifest fixture must be synthetic.")
        self.synthetic = export.synthetic
        for entry in export.entries:
            validate_manifest_page(entry.query, entry.response)
            key = entry.query.model_dump_json()
            if key in self._pages:
                raise ValueError("Duplicate query in the EP manifest export.")
            uri, params = manifest_request(entry.query)
            evidence = _provenance(
                uri,
                params,
                entry.response.model_dump_json().encode(),
                export.captured_at,
                "synthetic manifest fixture page"
                if fixture
                else "normalized public manifest export page",
            )
            evidence.record_id = entry.query.obs_id
            evidence.revision = entry.query.version
            self._pages[key] = EPMetadataRead(
                metadata=entry.response, provenance=evidence
            )

    def captured_queries(self) -> list[ProductManifestQuery]:
        return [ProductManifestQuery.model_validate_json(key) for key in sorted(self._pages)]

    async def read_manifest(
        self, query: ProductManifestQuery
    ) -> EPMetadataRead[PublicProductManifestPage] | None:
        page = self._pages.get(query.model_dump_json())
        return page.model_copy(deep=True) if page is not None else None

