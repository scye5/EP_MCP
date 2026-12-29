"""Read one bounded page of NASA GCN Circulars per submission-window query."""

import asyncio
import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Self
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    EventRecord,
    ProviderCapabilities,
    TimeWindow,
)

BASE = "https://gcn.nasa.gov"
PROVIDER = "GCN Circulars"


class _Index(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.next_href: str | None = None
        self.total: int | None = None
        self.in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self.in_script = True
        if tag == "a":
            fields = dict(attrs)
            href = fields.get("href") or ""
            match = re.fullmatch(r"/circulars/([0-9]+)(?:\?.*)?", href)
            if match:
                self.ids.append(match[1])
            if fields.get("aria-label") == "Next page":
                self.next_href = href

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.in_script = False

    def handle_data(self, data: str) -> None:
        prefix = "window.__remixContext = "
        if self.in_script and data.lstrip().startswith(prefix):
            # Parse only the inert JSON value embedded by the public search UI.
            state, _ = json.JSONDecoder().raw_decode(data.lstrip()[len(prefix) :])
            try:
                total = state["state"]["loaderData"][
                    "routes/circulars._archive._index"
                ]["totalItems"]
            except (TypeError, KeyError) as exc:
                raise ValueError("missing Circulars index metadata") from exc
            if type(total) is not int or total < 0:
                raise ValueError("invalid Circulars result count")
            self.total = total


class GcnProvider:
    def __init__(
        self,
        *,
        limit: int = 5,
        transport: httpx.AsyncBaseTransport | None = None,
        policy: HttpPolicy | None = None,
    ):
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("expected page size 1 through 20")
        self.limit = limit
        self.http = ArchiveHTTP(
            BASE, policy or HttpPolicy(max_bytes=150_000), transport=transport
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.http.__aexit__(*args)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=PROVIDER,
            operations=("search_events",),
            max_rows=self.limit,
            limitations=("Circular submission times only",),
        )

    async def search_events(
        self,
        window: TimeWindow | None = None,
        *,
        name: str | None = None,
        cursor: str | None = None,
    ) -> ArchiveQueryResult[EventRecord]:
        """Search submissions inclusively. Resume with the same window, keyword and page size."""
        start = window.start.astimezone(UTC) if window else None
        end = window.end.astimezone(UTC) if window else None
        query = dict(
            start=start.isoformat() if start else None,
            end=end.isoformat() if end else None,
            name=name,
            limit=self.limit,
            time_basis="circular submission UTC",
        )
        key = hashlib.sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()
        result = ArchiveQueryResult[EventRecord](
            request_id=key,
            query_limit=self.limit,
            pagination_supported=True,
            endpoint=BASE + "/circulars",
            outcome=ProviderOutcome(
                provider=PROVIDER,
                operation="search_events",
                query={**query},
                status="invalid_input",
            ),
        )
        if name is None and window is None:
            result.outcome.detail = "supply a submission window or search keyword"
            return result
        page = 1
        if cursor is not None:
            match = re.fullmatch(key + r":([1-9][0-9]{0,8})", cursor)
            if not match:
                result.outcome.detail = "cursor does not match query"
                return result
            page = int(match[1])
        if name is not None and (
            not name.strip() or not name.isprintable() or len(name) > 256
        ):
            result.outcome.detail = (
                "expected printable search keyword of 1 through 256 characters"
            )
            return result
        result.request_id = f"{key}:{page}"
        result.outcome.query["page"] = page
        # Pad the archive's coarse calendar filter, then check exact UTC milliseconds locally.
        params = {"view": "index", "limit": str(self.limit), "page": str(page)}
        try:
            if start and end:
                params["startDate"] = (start.date() - timedelta(days=1)).isoformat()
                params["endDate"] = (end.date() + timedelta(days=1)).isoformat()
        except OverflowError:
            result.outcome.detail = "window exceeds supported calendar bounds"
            return result
        if name is not None:
            params["query"] = name
        try:
            raw = await self.http.get("/circulars", params)
            index = _Index()
            index.feed(raw.decode())
            index.close()
            if index.total is None:
                raise ValueError("unrecognized results page")
            result.total_count = index.total
            remaining = max(0, index.total - (page - 1) * self.limit)
            if len(index.ids) != min(self.limit, remaining) or len(
                set(index.ids)
            ) != len(index.ids):
                raise ValueError("inconsistent result count")
            result.truncated = remaining > self.limit
            if result.truncated != (index.next_href is not None):
                raise ValueError("inconsistent continuation")
            if index.next_href is not None:
                link = urlsplit(index.next_href)
                if (
                    link.path != "/circulars"
                    or link.scheme
                    or link.netloc
                    or link.fragment
                    or sorted(parse_qsl(link.query))
                    != sorted({**params, "page": str(page + 1)}.items())
                ):
                    raise ValueError("invalid continuation")
                result.next_cursor = f"{key}:{page + 1}"
            result.evidence = (
                _source(
                    result.request_id,
                    "/circulars?" + urlencode(params),
                    raw,
                    "search index",
                ),
            )
        except (ArchiveHTTPError, ValueError) as exc:
            result.outcome.status = "unavailable"
            result.outcome.detail = str(exc)
            return result
        async def circular(identifier: str) -> EventRecord | str | None:
            """Read one indexed circular; ArchiveHTTP still spaces request starts."""
            path = f"/circulars/{identifier}.json"
            try:
                raw = await self.http.get(path)
                record = json.loads(raw)
                if (
                    not isinstance(record, dict)
                    or str(record.get("circularId")) != identifier
                    or type(record.get("createdOn")) is not int
                    or not isinstance(record.get("subject"), str)
                ):
                    raise ValueError("invalid circular metadata")
                submitted = datetime.fromtimestamp(record["createdOn"] / 1000, UTC)
                if window is None or window.start <= submitted <= window.end:
                    return EventRecord(
                        name=record["subject"],
                        event_type="GCN Circular",
                        qualification="Submission-time discovery; physical event epoch unresolved",
                        original=record,
                        provenance=[_source(identifier, path, raw, "circular JSON")],
                    )
            except (ArchiveHTTPError, ValueError, OverflowError, OSError) as exc:
                return f"Circular {identifier}: {exc}"
            return None

        # Overlap slow detail reads without changing index order or rate limiting.
        rows = await asyncio.gather(*(circular(identifier) for identifier in index.ids))
        result.items = [row for row in rows if isinstance(row, EventRecord)]
        warnings = [row for row in rows if isinstance(row, str)]
        result.warnings = tuple(warnings)
        result.outcome.status = (
            "partial"
            if warnings or result.truncated
            else ("ok" if result.items else "empty")
        )
        return result


def _source(identifier: str, path: str, raw: bytes, locator: str) -> Provenance:
    return Provenance(
        evidence_id=f"gcn:{identifier}",
        provider=PROVIDER,
        record_id=identifier,
        source_url=BASE + path,
        retrieved_at=datetime.now(UTC),
        field_locator=locator,
        extraction_method="bounded HTTP GET",
        response_sha256=hashlib.sha256(raw).hexdigest(),
    )
