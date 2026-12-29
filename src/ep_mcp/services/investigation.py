"""Coordinate guarded archive operations and assemble the scientific dossier."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, timedelta
from time import monotonic
from typing import Generic, Literal, TypeVar

from pydantic import JsonValue

from ep_mcp.models import EnergyBand, ProviderOutcome, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    ArchiveRecord,
    CatalogueSourceCount,
    Cone,
    Counterpart,
    EquatorialPosition,
    EventRecord,
    ObservationCoverage,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
    archive_request_id,
)
from ep_mcp.models.observation import Observation
from ep_mcp.models.remote_archive import ArchiveEvidence
from ep_mcp.services.query_cache import QueryCache
from ep_mcp.services.published_ep import notice_alias
from ep_mcp.services.association import (
    AssociationResult,
    BackgroundDensity,
    SearchPolicy,
    associate,
    association_region,
)
from ep_mcp.services.history import HistoricalInvestigation, assemble_history

LOGGER = logging.getLogger(__name__)
GCN_DOSSIER_PAGE_LIMIT = 8
P = TypeVar("P", bound=Record)
T = TypeVar("T", bound=ArchiveRecord)


class HistoryPoint(Record):
    position: EquatorialPosition
    window: TimeWindow | None = None


class EventSearch(Record):
    name: str | None = None
    window: TimeWindow | None = None
    cursor: str | None = None
    literal_name: bool = False

    def archive_name(self) -> str | None:
        """Quote an object name without interpreting it as GCN search syntax."""
        if not self.literal_name or self.name is None:
            return self.name
        escaped = self.name.translate(
            {ord(character): "\\" + character for character in '+-=&|!(){}[]^"~*?:/\\'}
        )
        return f'"{escaped}"'


@dataclass(frozen=True)
class ArchiveBudget:
    seconds: float
    slots: asyncio.Semaphore


@dataclass(frozen=True)
class ArchiveCall(Generic[P, T]):
    """One archive operation with bounded queue and execution times."""

    capabilities: ProviderCapabilities
    operation: str
    result_type: type[ArchiveQueryResult[T]]
    budget: ArchiveBudget
    invoke: Callable[[P], Awaitable[ArchiveQueryResult[T]]] | None
    cache: QueryCache[ArchiveQueryResult[T]] | None = None

    def skipped(
        self,
        query: dict[str, JsonValue],
        status: Literal["unavailable", "unsupported", "not_queried"],
        detail: str,
        *,
        retryable: bool | None = None,
    ) -> ArchiveQueryResult[T]:
        if self.invoke is None:
            status, detail = (
                "unavailable",
                "Archive access is disabled in offline mode. Use archive_mode=fixture for synthetic replay.",
            )
        outcome = ProviderOutcome(
            provider=self.capabilities.provider,
            release=self.capabilities.release,
            operation=self.operation,
            query=query,
            status=status,
            detail=detail,
            retryable=retryable,
        )
        return self.result_type(request_id=archive_request_id(outcome), outcome=outcome)

    async def run(self, params: P) -> ArchiveQueryResult[T]:
        if self.cache is not None:
            return await self.cache.get(
                params.model_dump_json(),
                lambda: self._run(params),
                lambda value: value.query_complete or (
                    self.operation == "search_events" and value.next_cursor is not None
                    and value.outcome.status == "partial" and not value.warnings
                ),
                short_ttl=60,
                retain_briefly=lambda value: (
                    value.outcome.status == "unavailable" and value.outcome.retryable is not False
                    or value.outcome.status == "partial" and bool(value.items)
                ),
            )
        return await self._run(params)

    async def _run(self, params: P) -> ArchiveQueryResult[T]:
        if self.invoke is None:
            return self.skipped(
                params.model_dump(mode="json"), "unavailable", "Archive disconnected."
            )
        diagnostic = {
            "provider": self.capabilities.provider,
            "operation": self.operation,
        }
        started = monotonic()
        acquired = False
        try:
            async with asyncio.timeout(self.budget.seconds):
                await self.budget.slots.acquire()
                acquired = True
                result = await self.invoke(params)
        except TimeoutError:
            LOGGER.warning("archive_timeout", extra=diagnostic)
            result = self.skipped(
                params.model_dump(mode="json"),
                "unavailable",
                "Archive operation exceeded the configured deadline." if acquired
                else "Archive concurrency queue exceeded the configured deadline.",
                retryable=True,
            )
        except Exception:
            LOGGER.error("archive_error", extra=diagnostic)
            result = self.skipped(
                params.model_dump(mode="json"),
                "unavailable",
                "Archive adapter execution failed.",
            )
        finally:
            if acquired:
                self.budget.slots.release()
        LOGGER.info(
            "archive_operation_completed",
            extra={
                **diagnostic,
                "release": result.outcome.release,
                "status": result.outcome.status,
                "elapsed_seconds": monotonic() - started,
                "returned_count": len(result.items),
            },
        )
        return result


@dataclass(frozen=True)
class CatalogueSearch:
    call: ArchiveCall[Cone, Counterpart]

    def capabilities(self) -> ProviderCapabilities:
        return self.call.capabilities

    async def cone_search(self, region: Cone) -> ArchiveQueryResult[Counterpart]:
        return await self.call.run(region)


@dataclass(frozen=True)
class Investigation:
    simbad: CatalogueSearch
    ned: CatalogueSearch
    gaia: CatalogueSearch
    surveys: tuple[ArchiveCall[Cone, XRayMeasurement], ...]
    limits: tuple[ArchiveCall[HistoryPoint, XRayMeasurement], ...]
    coverage: ArchiveCall[Cone, ObservationCoverage]
    gcn: ArchiveCall[EventSearch, EventRecord]
    gcn_page_limit: int = GCN_DOSSIER_PAGE_LIMIT
    public_live: bool = False
    nadc_first: bool = False
    wise_cache: QueryCache[ArchiveEvidence] | None = None
    direct_rosat: ArchiveCall[Cone, XRayMeasurement] | None = None
    gaia_screening: CatalogueSearch | None = None
    gaia_screening_count: ArchiveCall[Cone, CatalogueSourceCount] | None = None
    gcn_context_seconds: float = 30

    async def catalogue(
        self,
        observation: Observation,
        search: SearchPolicy,
        background: BackgroundDensity | None,
        *,
        gaia: CatalogueSearch | None = None,
        exclude: Callable[[Counterpart], bool] | None = None,
    ) -> AssociationResult:
        return await associate(
            observation,
            simbad=self.simbad,
            ned=self.ned,
            gaia=gaia or self.gaia,
            search=search,
            background=background,
            exclude=exclude,
        )

    async def xray(self, region: Cone) -> list[ArchiveQueryResult[XRayMeasurement]]:
        return list(await asyncio.gather(*(call.run(region) for call in self.surveys)))

    async def history(
        self, region: Cone, window: TimeWindow | None, band: EnergyBand | None
    ) -> HistoricalInvestigation:
        if window is None:
            limits, coverage, surveys = await asyncio.gather(
                self.point_history(region.center),
                self.coverage.run(region),
                self.xray(region),
            )
        else:
            # Survey and coverage cones lack verified observation-level filters.
            limits = await self.point_history(region.center, window)
            query: dict[str, JsonValue] = {
                "region": region.model_dump(mode="json"),
                "window": window.model_dump(mode="json"),
            }
            detail = "Cone searches lack observation-level time filtering."
            surveys = [
                call.skipped(query, "unsupported", detail) for call in self.surveys
            ]
            coverage = self.coverage.skipped(query, "unsupported", detail)
        return assemble_history(region, [*limits, *surveys], [coverage], band)

    async def point_history(
        self, position: EquatorialPosition, window: TimeWindow | None = None
    ) -> list[ArchiveQueryResult[XRayMeasurement]]:
        point = HistoryPoint(position=position, window=window)
        return list(await asyncio.gather(*(call.run(point) for call in self.limits)))

    async def event_context(
        self, context: EventSearch | None
    ) -> ArchiveQueryResult[EventRecord]:
        """Collect a bounded Circular search for one dossier."""
        if context is None:
            return self.gcn.skipped(
                {},
                "not_queried",
                "Supply an event name or a Circular submission window.",
            )
        deadline = asyncio.get_running_loop().time() + self.gcn_context_seconds
        try:
            async with asyncio.timeout_at(deadline):
                first = await self.gcn.run(context)
        except TimeoutError:
            return self.gcn.skipped(
                context.model_dump(mode="json"), "unavailable",
                "GCN dossier deadline expired before the first page.", retryable=True,
            )
        if first.next_cursor is None or first.outcome.status != "partial":
            return first

        result = first.model_copy(deep=True)
        usable_statuses = {"ok", "empty", "partial"}
        ids = {item.provenance[0].record_id for item in first.items}
        cursors = {context.cursor}
        requests: list[JsonValue] = [
            {"request_id": first.request_id, "status": first.outcome.status}
        ]
        for _ in range(self.gcn_page_limit - 1):
            cursor = result.next_cursor
            if cursor is None:
                break
            if cursor in cursors:
                result.warnings += ("GCN continuation cursor repeated.",)
                break
            cursors.add(cursor)
            try:
                async with asyncio.timeout_at(deadline):
                    page = await self.gcn.run(context.model_copy(update={"cursor": cursor}))
            except TimeoutError:
                result.warnings += ("GCN dossier deadline reached; resume with the next_cursor.",)
                result.outcome.retryable = True
                break
            requests.append(
                {
                    "request_id": page.request_id,
                    "status": page.outcome.status,
                    "detail": page.outcome.detail,
                }
            )
            result.evidence += page.evidence
            result.warnings += page.warnings
            if page.outcome.status not in usable_statuses:
                result.warnings += ("GCN continuation could not be read.",)
                result.outcome.retryable = page.outcome.retryable
                break
            if page.total_count != result.total_count:
                result.warnings += ("GCN result count changed during pagination.",)
            for item in page.items:
                key = item.provenance[0].record_id
                if key in ids:
                    result.warnings += ("GCN Circular repeated across pages.",)
                    continue
                ids.add(key)
                result.items.append(item)
            result.next_cursor = page.next_cursor
            result.truncated = page.truncated
            if page.outcome.status == "partial" and page.next_cursor is None:
                result.warnings += ("GCN terminal page was incomplete.",)

        result.outcome.query["page_requests"] = requests
        result.outcome.query["page_limit"] = self.gcn_page_limit
        if result.next_cursor is not None or result.truncated or result.warnings:
            result.outcome.status = "partial"
        else:
            result.outcome.status = "ok" if result.items else "empty"
        return result


def observation_region(observation: Observation, search: SearchPolicy) -> Cone:
    """Validate observation geometry against the public cone budget."""
    region = association_region(observation, search)
    if region.radius > 3600:
        raise ValueError("Search radius including padding must be at most 3600 arcsec.")
    return region


def observation_event(observation: Observation, *, fixture: bool) -> EventSearch | None:
    """Use a reported name or a bounded Circular submission window."""
    identity = observation.identity
    if (
        fixture
        and observation.provenance.context.synthetic
        and identity.id == "SIM-001"
    ):
        return EventSearch(name=identity.id)
    names = (identity.ep_name, identity.wxt_name, identity.src_name)
    for name in names:
        if name and re.fullmatch(r"EP\s*\d{6}[a-z]", name.strip(), re.IGNORECASE):
            compact = name.strip().replace(" ", "")
            return EventSearch(name=compact[:2].upper()+compact[2:].lower(), literal_name=True)
    alias = notice_alias(observation)
    if alias:
        name, epoch, _ = alias
        return EventSearch(name=name, literal_name=True, window=TimeWindow(
            start=epoch-timedelta(hours=12), end=epoch+timedelta(days=14)))
    for name in names:
        if name and name.strip() and name.isprintable() and len(name) <= 256:
            return EventSearch(name=name.strip(), literal_name=True)
    if observation.timing.obs_time:
        start = observation.timing.obs_time.astimezone(UTC)
        return EventSearch(
            window=TimeWindow(start=start, end=start + timedelta(days=7))
        )
    return None
