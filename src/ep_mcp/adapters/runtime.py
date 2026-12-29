"""Compose existing public archives, synthetic replay, or disconnected operations."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import TypeVar

from ep_mcp.adapters import fixtures
from ep_mcp.adapters.gaia import GaiaProvider
from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.mission_tables import (
    ErositaCatalogueProvider,
    RosatCoverageProvider,
    RosatHeasarcProvider,
)
from ep_mcp.adapters.ned import NedProvider
from ep_mcp.adapters.nadc import Search, prefer_nadc
from ep_mcp.adapters.nadc_erosita import nadc_erosita
from ep_mcp.adapters.rosat_priority import prefer_rosat
from ep_mcp.services.query_cache import QueryCache
from ep_mcp.adapters.simbad import AsyncSimbadProvider
from ep_mcp.adapters.xray_surveys import ErositaLimitProvider, ErositaProvider, RosatProvider
from ep_mcp.config import ServerConfig
from ep_mcp.models import ProviderOutcome, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    ArchiveRecord,
    CatalogueSourceCount,
    Cone,
    Counterpart,
    EventRecord,
    ObservationCoverage,
    EquatorialPosition,
    Operation,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
    archive_request_id,
)
from ep_mcp.services.investigation import (
    ArchiveBudget,
    ArchiveCall,
    CatalogueSearch,
    EventSearch,
    HistoryPoint,
    Investigation,
)

P = TypeVar("P", bound=Record)
T = TypeVar("T", bound=ArchiveRecord)
CATALOGUE = ArchiveQueryResult[Counterpart]
XRAY = ArchiveQueryResult[XRayMeasurement]
COVERAGE = ArchiveQueryResult[ObservationCoverage]
EVENTS = ArchiveQueryResult[EventRecord]


class ArchiveSetup:
    def __init__(self, config: ServerConfig):
        self.config = config
        self.budget = ArchiveBudget(
            config.archive_timeout, asyncio.Semaphore(config.archive_concurrency)
        )

    def call(
        self,
        provider: str,
        release: str | None,
        operation: Operation,
        result_type: type[ArchiveQueryResult[T]],
        invoke: Callable[[P], Awaitable[ArchiveQueryResult[T]]] | None = None,
        replay: Callable[[P], list[T]] | None = None,
    ) -> ArchiveCall[P, T]:
        fixture = self.config.archive_mode == "fixture"
        capabilities = ProviderCapabilities(
            provider=provider,
            release="synthetic-v1" if fixture else release,
            operations=(operation,),
        )

        async def synthetic(params: P) -> ArchiveQueryResult[T]:
            query = params.model_dump(mode="json")
            if isinstance(params, EventSearch) and not params.literal_name:
                query.pop("literal_name", None)
            outcome = ProviderOutcome(
                provider=provider,
                release=capabilities.release,
                operation=operation,
                query=query,
                status="empty",
            )
            if release:
                outcome.query["product"] = release
            if isinstance(params, Cone):
                outcome.query = {
                    "region": params.model_dump(mode="json"),
                    "position": params.center.model_dump(mode="json"),
                    "product": release,
                }
            items: list[T] = []
            if isinstance(params, EventSearch) and params.cursor:
                outcome.status, outcome.detail = (
                    "invalid_input",
                    "The fixture has no continuation pages.",
                )
            elif isinstance(params, HistoryPoint) and params.window:
                outcome.status, outcome.detail = (
                    "unsupported",
                    "Observation-level time filtering is unavailable.",
                )
            elif replay:
                items = replay(params)
                outcome.status = "ok" if items else "empty"
                if items and all(
                    isinstance(row, XRayMeasurement) and row.kind == "upper_limit"
                    for row in items
                ):
                    outcome.status = "nondetection"
            return result_type(
                request_id=archive_request_id(outcome),
                outcome=outcome,
                items=items,
                total_count=len(items),
            )

        return ArchiveCall(
            capabilities,
            operation,
            result_type,
            self.budget,
            synthetic if fixture else invoke,
            cache=QueryCache(self.config.archive_cache_seconds)
            if self.config.archive_mode == "live"
            else None,
        )


async def open_archives(config: ServerConfig, stack: AsyncExitStack) -> Investigation:
    """Own live clients and caches for one archive runtime."""
    setup = ArchiveSetup(config)
    if config.archive_mode != "live":
        return Investigation(
            CatalogueSearch(
                setup.call(
                    "SIMBAD",
                    None,
                    "cone_search",
                    CATALOGUE,
                    replay=fixtures.catalogue,
                )
            ),
            CatalogueSearch(
                setup.call(
                    "NED", None, "cone_search", CATALOGUE, replay=lambda region: []
                )
            ),
            CatalogueSearch(
                setup.call(
                    "Gaia", "DR3", "cone_search", CATALOGUE, replay=lambda region: []
                )
            ),
            tuple(
                setup.call(provider, release, "cone_search", XRAY, replay=replay)
                for provider, release, replay in (
                    ("ROSAT", "2RXS", fixtures.survey),
                    ("eROSITA", "DR1_Main", lambda region: []),
                )
            ),
            (
                _local_limit(setup, "HiLIGT", "RosatSurvey"),
                _local_limit(setup, "HiLIGT", "eROSITA"),
                _local_limit(setup, "eROSITA", "eRASS1"),
            ),
            setup.call(
                "ROSAT",
                "ROSMASTER",
                "query_coverage",
                COVERAGE,
                replay=fixtures.coverage,
            ),
            setup.call(
                "GCN Circulars", None, "search_events", EVENTS, replay=_fixture_events
            ),
        )

    policy = HttpPolicy(total_seconds=config.archive_timeout * 0.8)
    history_policy = policy.model_copy(update={
        "connect_seconds": min(5, config.archive_timeout / 5),
        "read_seconds": min(18, config.archive_timeout * 0.5),
        "total_seconds": min(25, config.archive_timeout * 0.8),
        "retries": 1,
    })
    simbad_page_timeout = min(15, config.archive_timeout / 3)
    simbad_policy = HttpPolicy(
        connect_seconds=min(5, simbad_page_timeout),
        read_seconds=simbad_page_timeout,
        total_seconds=simbad_page_timeout,
        retries=0,
    )
    simbad_page_size = min(50, config.archive_simbad_rows)
    simbad_fallback = await stack.enter_async_context(
        AsyncSimbadProvider(
            limit=config.archive_simbad_rows,
            page_size=simbad_page_size,
            mirror="harvard",
            policy=simbad_policy,
        )
    )
    simbad = await stack.enter_async_context(
        AsyncSimbadProvider(
            limit=config.archive_simbad_rows,
            page_size=simbad_page_size,
            policy=simbad_policy,
            fallback=simbad_fallback,
        )
    )
    ned = await stack.enter_async_context(
        NedProvider(
            limit=config.archive_ned_rows,
            policy=policy.model_copy(update={"max_bytes": 4_000_000})
            if config.archive_ned_rows > 1000
            else policy,
        )
    )
    gaia = await stack.enter_async_context(
        GaiaProvider(
            limit=config.archive_gaia_rows,
            policy=policy,
            page_size=min(250, config.archive_gaia_rows),
            cone_timeout=0.55 * config.archive_timeout,
            fallback_to_aip=True,
            screening_async=True,
        )
    )
    rosat = await stack.enter_async_context(RosatProvider(
        limit=25, policy=policy.model_copy(update={"total_seconds": config.archive_timeout * 0.30})
    ))
    rosat_heasarc = await stack.enter_async_context(RosatHeasarcProvider(
        limit=25, policy=policy.model_copy(update={"total_seconds": config.archive_timeout * 0.25})
    ))

    async def rosat_catalogue(region: Cone) -> XRAY:
        direct = await rosat.cone_search(region)
        if direct.query_complete or direct.items or direct.outcome.status == "invalid_input":
            return direct
        fallback = await rosat_heasarc.cone_search(region)
        fallback.evidence = direct.evidence + fallback.evidence
        fallback.warnings += (f"VizieR 2RXS incomplete ({direct.outcome.detail or direct.outcome.status}).",)
        return fallback
    erosita = await stack.enter_async_context(
        ErositaCatalogueProvider(
            limit=25,
            policy=policy.model_copy(update={"total_seconds": config.archive_timeout * (0.3 if config.nadc_first else 0.4)}),
        )
    )
    erosita_vizier = await stack.enter_async_context(
        ErositaProvider(
            limit=25,
            policy=policy.model_copy(update={"total_seconds": config.archive_timeout * (0.35 if config.nadc_first else 0.5)}),
        )
    )

    async def nadc_erosita_search(region: Cone) -> XRAY:
        return await nadc_erosita(region, 25, min(7, config.archive_timeout * 0.25))

    async def erosita_search(region: Cone) -> XRAY:
        return await prefer_erosita_catalogue(
            region, erosita.cone_search, erosita_vizier.cone_search,
            nadc_erosita_search if config.nadc_first else None,
        )

    coverage = await stack.enter_async_context(RosatCoverageProvider(policy=policy))
    gcn = await stack.enter_async_context(GcnProvider(policy=policy.model_copy(update={
        "max_bytes": 150_000, "connect_seconds": min(5, config.archive_timeout / 5),
        "read_seconds": min(8, config.archive_timeout / 3),
        "total_seconds": min(13, config.archive_timeout / 2), "retries": 1,
    })))
    # Enter the point-query providers independently so the exit stack also cleans up
    # a partial startup.
    hiligt_rosat = await stack.enter_async_context(
        HiligtProvider("RosatSurvey", policy=history_policy)
    )
    hiligt_erosita = await stack.enter_async_context(
        HiligtProvider("eROSITA", policy=history_policy)
    )
    hiligt_slew = await stack.enter_async_context(HiligtProvider("XMMslew", policy=history_policy))
    native_limit = await stack.enter_async_context(ErositaLimitProvider(
        policy=history_policy.model_copy(update={
            "connect_seconds": min(4, config.archive_timeout / 5),
            "read_seconds": min(12, config.archive_timeout / 3),
            "total_seconds": min(14, config.archive_timeout / 2),
            "retries": 0,
        })
    ))

    async def circulars(params: EventSearch) -> ArchiveQueryResult[EventRecord]:
        return await gcn.search_events(
            params.window, name=params.archive_name(), cursor=params.cursor
        )

    rosat_search = (
        prefer_rosat(rosat_catalogue, config.archive_timeout)
        if config.nadc_first
        else rosat_catalogue
    )
    simbad_search: Search = simbad.cone_search
    ned_search: Search = ned.cone_search
    gaia_search: Search = gaia.cone_search
    if config.nadc_first:
        gaia_search = prefer_nadc("Gaia", gaia_search, config.archive_gaia_rows, config.archive_timeout)
        simbad_search = prefer_nadc(
            "SIMBAD", simbad_search, config.archive_simbad_rows, config.archive_timeout
        )
        ned_search = prefer_nadc(
            "NED", ned_search, config.archive_ned_rows, config.archive_timeout
        )
    return Investigation(
        CatalogueSearch(
            setup.call("SIMBAD", None, "cone_search", CATALOGUE, simbad_search)
        ),
        CatalogueSearch(setup.call("NED", None, "cone_search", CATALOGUE, ned_search)),
        CatalogueSearch(
            setup.call("Gaia", "DR3", "cone_search", CATALOGUE, gaia_search)
        ),
        (
            setup.call("ROSAT", "2RXS", "cone_search", XRAY, rosat_search),
            setup.call("eROSITA", "DR1_Main", "cone_search", XRAY, erosita_search),
        ),
        (
            _live_limit(setup, "HiLIGT", "RosatSurvey", hiligt_rosat.query_history),
            _live_limit(setup, "HiLIGT", "eROSITA", hiligt_erosita.query_history),
            _live_limit(setup, "HiLIGT", "XMMslew", hiligt_slew.query_history),
            _live_limit(setup, "eROSITA", "eRASS1", native_limit.query_history),
        ),
        setup.call(
            "ROSAT", "ROSMASTER", "query_coverage", COVERAGE, coverage.query_coverage
        ),
        setup.call("GCN Circulars", None, "search_events", EVENTS, circulars),
        public_live=True,
        gaia_screening=CatalogueSearch(setup.call(
            "Gaia", "DR3", "cone_search", CATALOGUE, gaia.screening_sources
        )),
        gaia_screening_count=setup.call(
            "Gaia", "DR3", "screening_source_count", ArchiveQueryResult[CatalogueSourceCount],
            gaia.screening_count,
        ),
        direct_rosat=setup.call(
            "ROSAT", "2RXS", "cone_search", XRAY, rosat_catalogue
        ),
        wise_cache=QueryCache(config.archive_cache_seconds),
        nadc_first=config.nadc_first,
        gcn_page_limit=config.archive_gcn_pages,
        gcn_context_seconds=min(26, config.archive_timeout),
    )


def _local_limit(
    setup: ArchiveSetup, provider: str, release: str
) -> ArchiveCall[HistoryPoint, XRayMeasurement]:
    return setup.call(
        provider,
        release,
        "query_history",
        XRAY,
        replay=lambda query: fixtures.history(provider, release, query.position),
    )


async def prefer_erosita_catalogue(
    region: Cone,
    native: Callable[[Cone], Awaitable[XRAY]],
    vizier: Callable[[Cone], Awaitable[XRAY]],
    nadc: Callable[[Cone], Awaitable[XRAY]] | None = None,
) -> XRAY:
    """Prefer validated NADC DR1 detections, then eRODat and VizieR."""
    preferred = await nadc(region) if nadc is not None else None
    if preferred is not None and preferred.items and preferred.query_complete:
        return preferred

    primary = await native(region)
    if not primary.items and primary.outcome.status in ("unavailable", "partial"):
        fallback = await vizier(region)
        fallback.evidence = primary.evidence + fallback.evidence
        fallback.warnings += (
            f"eRODat DR1_Main {primary.outcome.status} ({primary.outcome.detail or 'unspecified'}); queried the VizieR DR1 main catalogue.",
        )
        primary = fallback
    if preferred is not None:
        if preferred.items and not primary.query_complete and not primary.items:
            preferred.evidence += primary.evidence
            preferred.warnings += primary.warnings + ("Native eROSITA catalogues were incomplete.",)
            return preferred
        primary.evidence += preferred.evidence
        primary.warnings += (
            f"NADC eROSITA did not supply complete DR1 detections ({preferred.outcome.detail or preferred.outcome.status}); used native catalogues.",
        )
    return primary


def _live_limit(
    setup: ArchiveSetup,
    provider: str,
    release: str,
    fetch: Callable[
        [EquatorialPosition, TimeWindow | None],
        Awaitable[ArchiveQueryResult[XRayMeasurement]],
    ],
) -> ArchiveCall[HistoryPoint, XRayMeasurement]:
    return setup.call(
        provider,
        release,
        "query_history",
        XRAY,
        invoke=lambda query: fetch(query.position, query.window),
    )


def _fixture_events(query: EventSearch) -> list[EventRecord]:
    return fixtures.events(query.name, query.window)
