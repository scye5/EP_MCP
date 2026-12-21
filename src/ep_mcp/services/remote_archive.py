"""Bound one public lookup and retain the scope of any direct fallback."""

import asyncio
import logging
from datetime import UTC, datetime
from time import monotonic

from ep_mcp.adapters import remote_archive as adapter
from ep_mcp.adapters.nadc import failure_reason
from ep_mcp.models.archive import ArchiveQueryResult, Cone, EventRecord, XRayMeasurement
from ep_mcp.models.remote_archive import ArchiveEvidence, ArchiveLookup
from ep_mcp.services.investigation import EventSearch, Investigation

LOGGER = logging.getLogger(__name__)


async def _direct(q: ArchiveLookup, archives: Investigation) -> ArchiveEvidence:
    notes = []
    pages: list[ArchiveQueryResult[EventRecord] | ArchiveQueryResult[XRayMeasurement]]
    if q.dataset == "allwise":
        async with archives.gcn.budget.slots:
            return await adapter.irsa(q)
    if q.dataset == "alerts":
        if q.alert_from == "atel":
            return ArchiveEvidence(
                lookup=q, route="nadc", operation=adapter.TOOLS[q.dataset],
                endpoint=adapter.nadc.URL, records=[], status="unavailable",
                warnings=["ATel selection requires a successful NADC MCP query."],
                retrieved_at=datetime.now(UTC),
            )
        # Keep the first page and its cursor even when a later page would time out.
        pages = [await archives.gcn.run(EventSearch(window=q.window))]
        notes.append(
            "First GCN submission-time page only. Continue with search_gcn_context and next_cursor. No ATel or spatial filtering. Context, not cone matches."
        )
    elif q.dataset == "hiligt":
        pages = [*await archives.point_history(q.position)]
        notes.append(
            "Direct mission results include detections and limits. Check kind and coverage."
        )
    else:
        assert q.radius_arcsec is not None
        cone = Cone(center=q.position, radius=q.radius_arcsec, unit="arcsec")
        survey = getattr(archives, "direct_rosat", None) or next(
            c for c in archives.surveys if c.capabilities.release == "2RXS"
        )
        pages = [await survey.run(cone)]
    records = [p.model_dump(mode="json") for p in pages]
    result = ArchiveEvidence(
        lookup=q,
        route="native",
        operation=q.dataset,
        endpoint="see individual archive results",
        records=records,
        warnings=notes,
        status="partial",
        retrieved_at=datetime.now(UTC),
    )
    if all(
        p.outcome.status
        in ("unavailable", "unsupported", "invalid_input", "not_queried")
        for p in pages
    ):
        result.status = "unavailable"
    elif q.dataset != "alerts" and all(p.query_complete for p in pages):
        result.status = "ok" if any(p.items for p in pages) else "empty"
    return result


async def lookup(q: ArchiveLookup, archives: Investigation) -> ArchiveEvidence:
    """Do not share a semaphore slot with nested direct archive calls."""
    if not archives.public_live:
        raise ValueError("Requires live archives")
    started = monotonic()
    if q.dataset == "allwise" and getattr(archives, "wise_cache", None) is not None:
        assert archives.wise_cache is not None
        result = await archives.wise_cache.get(
            q.model_dump_json(),
            lambda: _lookup(q, archives),
            lambda v: (
                v.status in ("ok", "empty") or (v.route == "nadc" and bool(v.records))
            ),
        )
    else:
        result = await _lookup(q, archives)
    LOGGER.info(
        "remote_archive_completed",
        extra={
            "provider": result.route,
            "operation": q.dataset,
            "status": result.status,
            "elapsed_seconds": monotonic() - started,
            "returned_count": len(result.records),
        },
    )
    return result


async def _lookup(q: ArchiveLookup, archives: Investigation) -> ArchiveEvidence:
    budget = archives.gcn.budget
    notes = []
    deadline = asyncio.get_running_loop().time() + budget.seconds
    if q.dataset == "alerts" and q.alert_from == "atel" and archives.nadc_first:
        # There is no equivalent direct ATel provider; give NADC the full budget.
        # Retry once on a transport timeout with a fresh MCP session.
        for attempt in range(2):
            try:
                remaining = deadline - asyncio.get_running_loop().time()
                async with asyncio.timeout(remaining / (2 - attempt)), budget.slots:
                    result = await adapter.remote(q)
                result.warnings.extend(notes)
                return result
            except Exception as exc:
                reason = failure_reason(exc)
                notes.append(f"NADC ATel attempt {attempt + 1} failed ({reason})")
                if reason not in ("TimeoutError", "ReadTimeout", "ConnectTimeout", "ConnectError", "ReadError", "RemoteProtocolError"):
                    break
        result = await _direct(q, archives)
        result.warnings.extend(notes)
        return result
    if archives.nadc_first:
        try:
            async with asyncio.timeout(min(15, budget.seconds / 3)), budget.slots:
                return await adapter.remote(q)
        except Exception as exc:
            notes.append(
                f"NADC {adapter.TOOLS[q.dataset]} fallback ({failure_reason(exc)})"
            )
    try:
        async with asyncio.timeout_at(deadline):
            result = await _direct(q, archives)
        result.warnings.extend(notes)
        return result
    except Exception as exc:
        return ArchiveEvidence(
            lookup=q,
            route="irsa" if q.dataset == "allwise" else "native",
            operation=q.dataset,
            endpoint=adapter.IRSA if q.dataset == "allwise" else "direct archives",
            records=[],
            warnings=[*notes, f"Direct lookup failed ({type(exc).__name__})"],
            status="unavailable",
            retrieved_at=datetime.now(UTC),
        )
