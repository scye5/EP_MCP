"""Internal asynchronous interfaces, independent of archive-specific HTTP contracts."""

from collections.abc import Iterable
from typing import Protocol

from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    EquatorialPosition,
    EventRecord,
    ObservationCoverage,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
)


class ArchiveProvider(Protocol):
    def capabilities(self) -> ProviderCapabilities: ...


class CatalogueProvider(ArchiveProvider, Protocol):
    async def cone_search(self, region: Cone) -> ArchiveQueryResult[Counterpart]: ...


class ObservationCoverageProvider(ArchiveProvider, Protocol):
    async def query_coverage(
        self, region: Cone
    ) -> ArchiveQueryResult[ObservationCoverage]: ...


class XRayArchiveProvider(ArchiveProvider, Protocol):
    async def query_history(
        self, position: EquatorialPosition, window: TimeWindow | None = None
    ) -> ArchiveQueryResult[XRayMeasurement]: ...


class EventArchiveProvider(ArchiveProvider, Protocol):
    async def search_events(
        self,
        window: TimeWindow | None = None,
        *,
        name: str | None = None,
        cursor: str | None = None,
    ) -> ArchiveQueryResult[EventRecord]: ...


def report_capabilities(
    providers: Iterable[ArchiveProvider],
) -> list[ProviderCapabilities]:
    """Describe configured adapters without contacting archives."""
    return [provider.capabilities() for provider in providers]
