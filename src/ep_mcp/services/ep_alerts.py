"""Search published alert reports and extract explicitly labeled measurements."""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from ep_mcp.adapters.atel import ATelProvider
from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.models import Epoch
from ep_mcp.models.archive import EquatorialPosition, EventRecord
from ep_mcp.models.ep_alerts_plans import (
    AlertSignificance,
    AlertSource,
    AlertUncertainty,
    EPAlertLookup,
    EPAlertLookupResult,
    EPAlertSourceResult,
    PublishedEPAlert,
)
from ep_mcp.services.investigation import EventSearch

NUMBER = r"[+-]?[0-9]{1,3}(?:\.[0-9]{1,12})?"
POSITION = re.compile(
    rf"\bR\.?\s*A\.?\s*[:=]\s*({NUMBER})\s*(?:deg(?:rees?)?|°)\s*[,;]\s*"
    rf"Dec\.?\s*[:=]\s*({NUMBER})\s*(?:deg(?:rees?)?|°)\s*\(?\s*(J2000|ICRS)\b\)?",
    re.I,
)
RADIUS = re.compile(
    rf"\b(?:uncertainty|error(?: radius)?)\s+of\s+({NUMBER})\s*(arcmin|arcsec|deg)\b"
    r"\s*\(([^)]{1,150})\)",
    re.I,
)
DETECTION_TIME = re.compile(
    r"\b(?:detected|discovered|triggered)\s+(?:at|on)\s+"
    r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?)\s*\(UTC\)",
    re.I,
)
SIGNIFICANCE = re.compile(
    rf"\b(?:detection|image) significance\s*(?:of|[:=])\s*({NUMBER})\s*(?:sigma\b|σ)",
    re.I,
)
IDENTIFIERS = {
    "obs_id": re.compile(r"\bobs[_ ]?id\s*[:=]\s*([0-9]{11})(?![\w-])", re.I),
    "so_id": re.compile(r"\bso[_ ]?id\s*[:=]\s*([0-9A-Za-z]+)(?![\w-])", re.I),
    "id": re.compile(
        r"\b(?:EP|TDIC)\s+(?:candidate(?:[- ]source)?\s+)?id\s*[:=]\s*([0-9A-Za-z]+)(?![\w-])",
        re.I,
    ),
}


def _epoch(value: str) -> Epoch:
    return Epoch(value=value, format="iso", scale="UTC")


def _localization(
    body: str,
) -> tuple[EquatorialPosition | None, AlertUncertainty | None]:
    matches = list(POSITION.finditer(body))
    if len(matches) != 1:
        return None, None
    match = matches[0]
    ra, dec = float(match[1]), float(match[2])
    if not (0 <= ra < 360 and -90 <= dec <= 90):
        return None, None
    position = EquatorialPosition(
        ra_deg=ra,
        dec_deg=dec,
        frame="ICRS" if match[3].upper() == "ICRS" else "FK5_J2000",
    )
    radius = RADIUS.match(
        body[match.end() :].lstrip(" ,;").removeprefix("with an ").removeprefix("with ")
    )
    if (
        radius is None
        or float(radius[1]) < 0
        or not re.search(r"\bradius\b", radius[3], re.I)
    ):
        return position, None
    unit = cast(Literal["deg", "arcmin", "arcsec"], radius[2].lower())
    confidence = re.search(
        r"\b(100|[0-9]{1,2}(?:\.[0-9]+)?)\s*%\s*(?:C\.?L\.?|confidence)\b",
        radius[3],
        re.I,
    )
    systematic = (
        True if re.search(r"\bstatistical and systematic\b", radius[3], re.I) else None
    )
    scale = {"deg": 3600, "arcmin": 60, "arcsec": 1}[unit]
    return position, AlertUncertainty(
        radius_arcsec=float(radius[1]) * scale,
        reported_radius=float(radius[1]),
        reported_unit=unit,
        containment_probability=float(confidence[1]) / 100 if confidence else None,
        systematic_included=systematic,
    )


def _reported_detection(body: str) -> Epoch | None:
    values = set(DETECTION_TIME.findall(body))
    if len(values) != 1:
        return None
    value = values.pop().replace(" ", "T") + "Z"
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return None
    return _epoch(value)


def _publication(
    record: EventRecord, source: AlertSource, query: EPAlertLookup
) -> PublishedEPAlert | None:
    subject = record.name
    if not subject:
        return None
    raw = record.original
    body = raw.get("body")
    body = body if isinstance(body, str) else ""
    searchable = f"{subject} {body}"
    name = query.name
    if name and not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", searchable, re.I):
        if str(raw.get("eventId", "")).casefold() != name.casefold():
            return None
    identifiers: dict[str, str] = {}
    for key, pattern in IDENTIFIERS.items():
        values = set(pattern.findall(searchable))
        if len(values) == 1:
            identifiers[key] = values.pop()
        requested = getattr(query, key)
        if requested is not None and identifiers.get(key) != str(requested):
            return None
    created = raw.get("createdOn")
    issued = (
        (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=created)).isoformat()
        if type(created) is int
        else raw.get("issued")
    )
    position, error = _localization(body)
    values = set(SIGNIFICANCE.findall(body))
    significance = (
        AlertSignificance(
            value=float(values.pop()),
            metric="reported detection significance",
            unit="sigma",
        )
        if len(values) == 1
        else None
    )
    event_id = raw.get("eventId")
    if not isinstance(event_id, str) or not event_id.strip():
        names = set(re.findall(r"\bEP[0-9]{6}[a-z]\b", subject, re.I))
        event_id = names.pop() if len(names) == 1 else None
    provenance = record.provenance[0]
    revision = raw.get("version")
    return PublishedEPAlert(
        source=source,
        publication_id=provenance.record_id or provenance.evidence_id,
        subject=subject,
        event_id=event_id,
        revision=revision if type(revision) is int else None,
        obs_id=identifiers.get("obs_id"),
        so_id=identifiers.get("so_id"),
        id=identifiers.get("id"),
        position=position,
        uncertainty=error,
        trigger_epoch=_reported_detection(body),
        issued_epoch=_epoch(issued) if isinstance(issued, str) else None,
        significance=significance,
        provenance=provenance,
        synthetic=False,
    )


class EPAlertLookupService:
    def __init__(
        self, gcn: GcnProvider | None = None, atel: ATelProvider | None = None
    ) -> None:
        self.gcn = gcn
        self.atel = atel

    async def lookup(self, query: EPAlertLookup) -> EPAlertLookupResult:
        sources = await asyncio.gather(
            *(self._lookup(source, query) for source in query.sources)
        )
        return EPAlertLookupResult(sources=tuple(sources))

    async def _lookup(
        self, source: AlertSource, query: EPAlertLookup
    ) -> EPAlertSourceResult:
        if source == "ep_fxt":
            return EPAlertSourceResult(
                source=source,
                status="unsupported",
                detail="TDIC token required. The FXT alert query and response schema are undocumented.",
            )
        provider = self.gcn if source == "gcn" else self.atel
        if provider is None:
            return EPAlertSourceResult(
                source=source,
                status="unavailable",
                detail="Enable --ep-alerts-live or use live archive mode.",
            )
        keyword = next(
            (
                str(value)
                for value in (query.name, query.obs_id, query.so_id, query.id)
                if value is not None
            ),
            None,
        )
        if isinstance(provider, GcnProvider):
            name = EventSearch(name=keyword, literal_name=True).archive_name()
            page = await provider.search_events(
                query.window, name=name, cursor=query.gcn_cursor
            )
        else:
            page = await provider.search_events(
                query.window, name=keyword, publication_id=query.atel_publication_id
            )
        if page.outcome.status in ("unavailable", "invalid_input"):
            return EPAlertSourceResult(
                source=source, status=page.outcome.status, detail=page.outcome.detail
            )
        items = tuple(
            alert
            for row in page.items
            if (alert := _publication(row, source, query)) is not None
        )
        return EPAlertSourceResult(
            source=source,
            status="partial"
            if page.outcome.status == "partial"
            else ("ok" if items else "empty"),
            items=items,
            next_cursor=page.next_cursor,
            detail="; ".join(page.warnings)
            if page.warnings
            else (
                "Search results exceed this page's retrieval limit."
                if page.truncated
                else None
            ),
        )
