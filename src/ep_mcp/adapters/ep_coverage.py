"""Anonymous TDIC coverage and equivalent credential-free replay providers."""

import hashlib
import json
from datetime import UTC, datetime
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Literal, Protocol, Self

import httpx
from pydantic import AwareDatetime, ValidationError

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Provenance, Record
from ep_mcp.models.ep_coverage import (
    CoverageLookup,
    CoveragePage,
    CoverageQuery,
    CoverageStatus,
)
from ep_mcp.services.ep_products import TDIC_ORIGIN

COVERAGE_PATH = "/ep/api/science/coverage/query"
COVERAGE_URL = TDIC_ORIGIN + COVERAGE_PATH
COVERAGE_OPERATION = "POST " + COVERAGE_PATH
MAX_EXPORT_BYTES = 8_000_000


class EPCoverageProvider(Protocol):
    @property
    def synthetic(self) -> bool: ...

    async def query_coverage(self, query: CoverageQuery) -> CoverageLookup: ...


def _provenance(
    query: CoverageQuery, received_at: datetime, body: bytes, extraction: str
) -> Provenance:
    request = json.dumps(
        query.upstream_body(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    request_hash = hashlib.sha256(request).hexdigest()
    return Provenance(
        evidence_id=f"ep-coverage:{request_hash}",
        provider="Einstein Probe TDIC",
        record_id=request_hash,
        source_url=COVERAGE_URL,
        retrieved_at=received_at,
        field_locator="/",
        extraction_method=extraction,
        request_sha256=request_hash,
        response_sha256=hashlib.sha256(body).hexdigest(),
    )


HTTP_ERRORS: dict[int, tuple[CoverageStatus, str]] = {
    400: ("invalid_request", "EP rejected the query or cursor."),
    401: ("access_denied", "EP denied the anonymous public coverage request."),
    403: ("access_denied", "EP denied the anonymous public coverage request."),
    409: (
        "stale_cursor",
        "The EP archive snapshot changed. Restart from the first page.",
    ),
    413: (
        "query_too_broad",
        "The query exceeded EP's detector-record limit. Use a shorter time range.",
    ),
    422: ("invalid_request", "EP rejected the query or cursor."),
}


class LiveEPCoverageProvider:
    """Use only the documented public JSON operation, with no session or token."""

    @property
    def synthetic(self) -> bool:
        return self._synthetic

    def __init__(
        self,
        *,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = ArchiveHTTP(
            TDIC_ORIGIN,
            policy or HttpPolicy(total_seconds=25, max_bytes=128_000, retries=1),
            transport=transport,
            accept_cookies=False,
            trust_env=False,
        )
        self._synthetic = isinstance(transport, httpx.MockTransport)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._http.__aexit__(*args)

    async def query_coverage(self, query: CoverageQuery) -> CoverageLookup:
        try:
            response = await self._http.post_json(
                COVERAGE_PATH,
                query.upstream_body(),
                headers={"Accept": "application/json"},
            )
        except ArchiveHTTPError as exc:
            status, detail = HTTP_ERRORS.get(
                exc.status or 0,
                ("unavailable", "EP public coverage could not be retrieved."),
            )
            return CoverageLookup(
                query=query,
                source="live",
                synthetic=self._synthetic,
                status=status,
                truncated=exc.status == 413 or exc.kind == "oversize",
                upstream_status=exc.status,
                retryable=exc.retryable,
                detail=detail,
            )

        evidence = _provenance(
            query, datetime.now(UTC), response.body, COVERAGE_OPERATION
        )
        try:
            if response.status != 200 or response.content_type != "application/json":
                raise ValueError("Expected a successful EP coverage JSON response.")
            page = CoveragePage.model_validate_json(response.body, strict=True)
            page.validate_for(query)
        except (ValidationError, ValueError):
            return CoverageLookup(
                query=query,
                source="live",
                synthetic=self._synthetic,
                status="invalid_response",
                upstream_status=response.status,
                detail="EP returned an unexpected public coverage response.",
                provenance=evidence,
            )
        return CoverageLookup(
            query=query,
            source="live",
            synthetic=self._synthetic,
            status="ok",
            coverage=page,
            upstream_status=response.status,
            provenance=evidence,
        )


class CoverageCapture(Record):
    query: CoverageQuery
    response: CoveragePage


class CoverageExport(Record):
    """Local collection of public JSON pages and their original query selectors."""

    schema_version: Literal["1"]
    synthetic: bool
    captured_at: AwareDatetime
    entries: list[CoverageCapture]


class OfflineEPCoverageProvider:
    """Replay captured pages by full query. Uncaptured queries stay unavailable."""

    @property
    def synthetic(self) -> bool:
        return self._synthetic

    def __init__(
        self, path: Path | Traversable | None = None, *, fixture: bool = False
    ) -> None:
        self._source: Literal["fixture", "offline"] = (
            "fixture" if fixture else "offline"
        )
        self._synthetic = fixture
        self._entries: dict[str, tuple[CoveragePage, Provenance]] = {}
        if fixture:
            path = files("ep_mcp.adapters").joinpath("data/synthetic_coverage.json")
        if path is None:
            return
        with path.open("rb") as handle:
            data = handle.read(MAX_EXPORT_BYTES + 1)
        if len(data) > MAX_EXPORT_BYTES:
            raise ValueError("EP coverage export exceeds the size limit.")
        export = CoverageExport.model_validate_json(data, strict=True)
        if fixture and not export.synthetic:
            raise ValueError("The coverage fixture must be synthetic.")
        self._synthetic = export.synthetic
        for entry in export.entries:
            entry.response.validate_for(entry.query)
            key = entry.query.model_dump_json()
            if key in self._entries:
                raise ValueError("Duplicate query in the EP coverage export.")
            evidence = _provenance(
                entry.query,
                export.captured_at,
                entry.response.model_dump_json().encode(),
                "synthetic fixture page"
                if fixture
                else "normalized public coverage export page",
            )
            self._entries[key] = entry.response, evidence

    async def query_coverage(self, query: CoverageQuery) -> CoverageLookup:
        entry = self._entries.get(query.model_dump_json())
        if entry is None:
            return CoverageLookup(
                query=query,
                source=self._source,
                synthetic=self._synthetic,
                status="not_captured",
                detail="This public coverage query and page are absent from the configured export.",
            )
        page, evidence = entry
        return CoverageLookup(
            query=query,
            source=self._source,
            synthetic=self._synthetic,
            status="ok",
            coverage=page.model_copy(deep=True),
            provenance=evidence.model_copy(deep=True),
        )
