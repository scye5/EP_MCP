"""Coordinate guarded archive operations and assemble the scientific dossier."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Generic, Literal, TypeVar
from uuid import uuid4

from pydantic import JsonValue

from ep_mcp.models import EnergyBand, ProviderOutcome, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    ArchiveRecord,
    Cone,
    Counterpart,
    EquatorialPosition,
    EventRecord,
    ObservationCoverage,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
)
from ep_mcp.models.observation import Observation
from ep_mcp.services.assessment import CandidateDossier, build_dossier, observation_band
from ep_mcp.services.association import (
    AssociationResult,
    BackgroundDensity,
    SearchPolicy,
    associate,
    association_region,
)
from ep_mcp.services.history import HistoricalInvestigation, assemble_history

LOGGER = logging.getLogger(__name__)
P = TypeVar("P", bound=Record)
T = TypeVar("T", bound=ArchiveRecord)


class HistoryPoint(Record):
    position: EquatorialPosition
    window: TimeWindow | None = None


class EventSearch(Record):
    name: str | None = None
    window: TimeWindow | None = None
    cursor: str | None = None


@dataclass(frozen=True)
class ArchiveBudget:
    seconds: float
    slots: asyncio.Semaphore


@dataclass(frozen=True)
class ArchiveCall(Generic[P, T]):
    """One operation with a deadline that includes waiting for a concurrency slot."""

    capabilities: ProviderCapabilities
    operation: str
    result_type: type[ArchiveQueryResult[T]]
    budget: ArchiveBudget
    invoke: Callable[[P], Awaitable[ArchiveQueryResult[T]]] | None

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
                "Archive access is disabled in offline mode.",
            )
        return self.result_type(
            request_id=uuid4().hex,
            outcome=ProviderOutcome(
                provider=self.capabilities.provider,
                release=self.capabilities.release,
                operation=self.operation,
                query=query,
                status=status,
                detail=detail,
                retryable=retryable,
            ),
        )

    async def run(self, params: P) -> ArchiveQueryResult[T]:
        if self.invoke is None:
            return self.skipped(
                params.model_dump(mode="json"), "unavailable", "Archive disconnected."
            )
        diagnostic = {
            "provider": self.capabilities.provider,
            "operation": self.operation,
        }
        try:
            async with asyncio.timeout(self.budget.seconds):
                async with self.budget.slots:
                    return await self.invoke(params)
        except TimeoutError:
            LOGGER.warning("archive_timeout", extra=diagnostic)
            return self.skipped(
                params.model_dump(mode="json"),
                "unavailable",
                "Archive operation exceeded the configured deadline.",
                retryable=True,
            )
        except Exception:
            LOGGER.error("archive_error", extra=diagnostic)
            return self.skipped(
                params.model_dump(mode="json"),
                "unavailable",
                "Archive adapter execution failed.",
            )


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

    async def catalogue(
        self,
        observation: Observation,
        search: SearchPolicy,
        background: BackgroundDensity | None,
    ) -> AssociationResult:
        return await associate(
            observation,
            simbad=self.simbad,
            ned=self.ned,
            gaia=self.gaia,
            search=search,
            background=background,
        )

    async def xray(self, region: Cone) -> list[ArchiveQueryResult[XRayMeasurement]]:
        return list(await asyncio.gather(*(call.run(region) for call in self.surveys)))

    async def history(
        self, region: Cone, window: TimeWindow | None, band: EnergyBand | None
    ) -> HistoricalInvestigation:
        point = HistoryPoint(position=region.center, window=window)
        limit_queries = asyncio.gather(*(call.run(point) for call in self.limits))
        if window is None:
            limits, coverage, surveys = await asyncio.gather(
                limit_queries,
                self.coverage.run(region),
                self.xray(region),
            )
        else:
            # Survey and coverage cones lack verified observation-level filters.
            limits = await limit_queries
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

    async def vet(
        self,
        observation: Observation,
        search: SearchPolicy,
        background: BackgroundDensity | None,
        *,
        region: Cone,
        context: EventSearch | None,
    ) -> CandidateDossier:
        association, history, events = await asyncio.gather(
            self.catalogue(observation, search, background),
            self.history(region, None, observation_band(observation)),
            self.event_context(context),
        )
        return build_dossier(association, history=history, gcn_queries=[events])

    async def event_context(
        self, context: EventSearch | None
    ) -> ArchiveQueryResult[EventRecord]:
        return (
            await self.gcn.run(context)
            if context
            else self.gcn.skipped(
                {},
                "not_queried",
                "Supply an event name or a Circular submission window.",
            )
        )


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
    for name in (identity.ep_name, identity.wxt_name, identity.src_name):
        if name and name.strip() and name.isprintable() and len(name) <= 256:
            return EventSearch(name=name.strip())
    if observation.timing.obs_time:
        start = observation.timing.obs_time.astimezone(UTC)
        return EventSearch(
            window=TimeWindow(start=start, end=start + timedelta(days=7))
        )
    return None
