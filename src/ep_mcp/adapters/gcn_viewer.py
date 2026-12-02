"""Historical Classic notice metadata and publisher-assigned event groups from HEASARC."""

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Self
from urllib.parse import urlencode
from uuid import uuid4

import httpx

from ep_mcp.adapters.gcn_notices import classic_burst_localization
from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Epoch, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    EventRecord,
    ProviderCapabilities,
    TimeWindow,
)

BASE = "https://heasarc.gsfc.nasa.gov/wsgi-scripts/tach/gcn_v2/tach.wsgi"
NOTICE = "allEventNoticeDetails"
CIRCULAR = "allCirculars"


class GcnViewerProvider:
    """Query only the read-only connections used by NASA's published Viewer client."""

    def __init__(
        self, *, limit: int = 10, transport: httpx.AsyncBaseTransport | None = None
    ):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("expected 1 to 50 reports")
        self.limit = limit
        self.http = ArchiveHTTP(
            BASE + "/", HttpPolicy(max_bytes=150000), transport=transport
        )

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider="GCN Viewer",
            operations=("search_events",),
            max_rows=self.limit,
            limitations=(
                "Classic archive coverage unknown; discovery dates and notice trigger epochs can differ",
            ),
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.http.__aexit__(*args)

    async def search_events(
        self,
        window: TimeWindow | None = None,
        *,
        name: str | None = None,
        cursor: str | None = None,
    ) -> ArchiveQueryResult[EventRecord]:
        """Filter on reported trigger UTC within a padded Viewer calendar-date query."""
        return await self._page(NOTICE, window, name, None, cursor)

    async def event_circulars(
        self, event_id: int, *, cursor: str | None = None
    ) -> ArchiveQueryResult[EventRecord]:
        """Retrieve associated Circulars by the Viewer's event key across dates."""
        return await self._page(CIRCULAR, None, None, event_id, cursor)

    async def _read_notice(self, item: EventRecord, rid: str) -> None:
        """Attach the published lines to their metadata record, with a separate digest."""
        if not re.fullmatch(r"[0-9]{1,12}", rid):
            raise ValueError("invalid Viewer notice ID")
        query = (
            "{noticeBodyById(id:"
            + rid
            + " first:100){pageInfo{hasNextPage} edges{node{textval}}}}"
        )
        raw = await self.http.get("graphql", {"query": query})
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("errors"):
            raise ValueError("Viewer notice query failed")
        page = payload["data"]["noticeBodyById"]
        lines = page["edges"]
        if not isinstance(lines, list) or not lines or len(lines) > 100:
            raise ValueError("invalid notice lines")
        block = "\n".join(line["node"]["textval"] for line in lines)
        digest = hashlib.sha256(raw).hexdigest()
        item.provenance.append(
            Provenance(
                provider="GCN Viewer",
                record_id=rid,
                evidence_id="sha256:" + digest,
                source_url=BASE + "/graphql?" + urlencode({"query": query}),
                retrieved_at=datetime.now(UTC),
                response_sha256=digest,
                field_locator="noticeBodyById.edges",
                extraction_method="Viewer GraphQL GET",
            )
        )
        item.original["notice"] = block
        if page["pageInfo"]["hasNextPage"] is not False:
            raise ValueError("notice text exceeds 100-line budget")
        item.localization = classic_burst_localization(block)

    async def _page(
        self,
        connection: str,
        window: TimeWindow | None,
        name: str | None,
        event_id: int | None,
        cursor: str | None,
    ) -> ArchiveQueryResult[EventRecord]:
        result = ArchiveQueryResult[EventRecord](
            request_id=str(uuid4()),
            query_limit=self.limit,
            pagination_supported=True,
            endpoint=BASE + "/graphql",
            outcome=ProviderOutcome(
                provider="GCN Viewer",
                operation="search_events",
                status="invalid_input",
                query={
                    "connection": connection,
                    "window": window.model_dump(mode="json") if window else None,
                    "name": name,
                    "viewer_event_id": event_id,
                    "limit": self.limit,
                },
            ),
        )
        args = [f"first:{self.limit}"]
        if connection == CIRCULAR:
            if type(event_id) is not int or not 0 < event_id < 2**31:
                result.outcome.detail = "invalid Viewer event ID"
                return result
            args.append(f"evtid:{event_id}")
        elif window is None:
            result.outcome.detail = "trigger window required"
            return result
        else:
            try:
                start = window.start.astimezone(UTC).date() - timedelta(days=1)
                end = window.end.astimezone(UTC).date() + timedelta(days=1)
            except OverflowError:
                result.outcome.detail = "date outside supported range"
                return result
            args.extend([f'date1:"{start}"', f'date2:"{end}"'])
        fingerprint = hashlib.sha256(
            json.dumps(result.outcome.query, sort_keys=True).encode()
        ).hexdigest()
        if cursor:
            match = re.fullmatch(fingerprint + r":([a-zA-Z0-9+/=]{1,256})", cursor)
            if not match:
                result.outcome.detail = "cursor does not match query"
                return result
            args.append("after:" + json.dumps(match[1]))
        fields = (
            "id_ evtid cid subject"
            if connection == CIRCULAR
            else "id_ evtid event trigger date error mission subject ra dec"
        )
        query = (
            "{"
            + connection
            + "("
            + " ".join(args)
            + "){totalCount pageInfo{hasNextPage endCursor} edges{node{"
            + fields
            + "}}}}"
        )
        try:
            raw = await self.http.get("graphql", {"query": query})
            payload = json.loads(raw)
            if payload.get("errors"):
                raise ValueError("Viewer GraphQL error")
            page = payload["data"][connection]
            total = page.get("totalCount")
            if total is not None and (type(total) is not int or total < 0):
                raise ValueError("invalid Viewer totalCount")
            result.total_count = total
            edges = page["edges"]
            info = page["pageInfo"]
            if (
                not isinstance(edges, list)
                or len(edges) > self.limit
                or type(info["hasNextPage"]) is not bool
            ):
                raise ValueError("invalid page")
            if total is not None and (
                total < len(edges)
                or (not cursor and not info["hasNextPage"] and total != len(edges))
            ):
                raise ValueError("Viewer totalCount contradicts pageInfo")
            result.truncated = info["hasNextPage"]
            if result.truncated:
                token = info["endCursor"]
                if (
                    not isinstance(token, str)
                    or not re.fullmatch(r"[a-zA-Z0-9+/=]{1,256}", token)
                    or f"{fingerprint}:{token}" == cursor
                ):
                    raise ValueError("invalid continuation")
                result.next_cursor = f"{fingerprint}:{token}"
            digest = hashlib.sha256(raw).hexdigest()
            source = Provenance(
                provider="GCN Viewer",
                record_id=connection,
                evidence_id="sha256:" + digest,
                source_url=BASE + "/graphql?" + urlencode({"query": query}),
                retrieved_at=datetime.now(UTC),
                response_sha256=digest,
                field_locator=connection,
                extraction_method="Viewer GraphQL GET",
            )
            result.evidence = (source,)
            warnings = []
            for i, edge in enumerate(edges):
                try:
                    node = edge["node"]
                    epoch = None
                    if connection == NOTICE:
                        # The Viewer displays its offsetless trigger timestamps as UTC.
                        stamp = datetime.fromisoformat(node["trigger"])
                        if stamp.tzinfo is None:
                            stamp = stamp.replace(tzinfo=UTC)
                        if (
                            not window
                            or not window.start <= stamp <= window.end
                            or (name and node["event"] != name)
                        ):
                            continue
                        epoch = Epoch(
                            value=stamp.isoformat(), format="iso", scale="UTC"
                        )
                    elif node["evtid"] != event_id or not node.get("cid"):
                        raise ValueError("wrong event or missing circular ID")
                    rid = str(node["id_"])
                    result.items.append(
                        EventRecord(
                            name=node["subject"],
                            event_type="GCN Circular"
                            if connection == CIRCULAR
                            else "GCN Classic Notice",
                            epoch=epoch,
                            original=node,
                            qualification="Viewer archive event grouping",
                            provenance=[
                                source.model_copy(
                                    update={
                                        "record_id": rid,
                                        "field_locator": f"{connection}.edges[{i}]",
                                    }
                                )
                            ],
                        )
                    )
                    if connection == NOTICE:
                        await self._read_notice(result.items[-1], rid)
                except (ArchiveHTTPError, KeyError, TypeError, ValueError) as exc:
                    warnings.append(f"Row {i}: {exc}")
            result.warnings = tuple(warnings)
            result.outcome.status = (
                "partial"
                if result.truncated or warnings
                else ("ok" if result.items else "empty")
            )
        except (
            ArchiveHTTPError,
            AttributeError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            result.outcome.status = "unavailable"
            result.outcome.detail = str(exc)
        return result
