"""Search published alert reports and extract explicitly labeled measurements."""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from ep_mcp.adapters.atel import ATelProvider
from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.models import Epoch
from ep_mcp.models.archive import EventRecord, NativeQuantity
from ep_mcp.models.ep_alerts_plans import (
    AlertSignificance,
    AlertSource,
    AlertUncertainty,
    EPAlertLookup,
    EPAlertLookupResult,
    EPAlertSourceResult,
    PublishedEPAlert,
    ReportedAlertPosition,
    ReportedSignalToNoise,
)
from ep_mcp.services.investigation import EventSearch

NUMBER = r"[+-]?[0-9]{1,3}(?:\.[0-9]{1,12})?"
DEGREE = r"(?:deg(?:rees?)?\b|°)"
POSITION = re.compile(
    r"\bR\.?\s*A\.?\s*(?:\((?P<ra_frame>J2000|ICRS)\)\s*)?[:=]\s*"
    rf"(?P<ra>{NUMBER})(?![\d.:])\s*(?P<ra_unit>{DEGREE})?"
    r"(?:\s*[,;][ \t\r\n]*|[ \t]*\r?\n[ \t\r\n]*)"
    r"Dec\.?\s*(?:\((?P<dec_frame>J2000|ICRS)\)\s*)?[:=]\s*"
    rf"(?P<dec>{NUMBER})(?![\d:]|\.\d)(?:\s*(?P<dec_unit>{DEGREE}))?"
    r"(?:\s*\(?\s*(?P<frame>J2000|ICRS)\b\)?)?",
    re.I,
)
RADIUS = re.compile(
    r"(?:with\s+(?:an?\s+)?)?(?:uncertainty|error)(?P<radius_label>\s+radius)?\s+of\s+"
    rf"(?P<value>{NUMBER})\s*(?P<unit>arcmin|arcsec|deg)\b"
    r"(?P<in_radius>\s+in radius)?\s*\((?P<qualifier>[^)]{1,150})\)",
    re.I,
)
DETECTION_TIME = re.compile(
    r"\b(?:detected|discovered|triggered)\s+(?:at|on)\s+"
    r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?)\s*\(UTC\)",
    re.I,
)
SEXAGESIMAL_REPEAT = re.compile(
    r"^,\s*which is\s+R\.?A\.?\s*=\s*[0-9:.]+\s*,\s*"
    r"Dec\.?\s*=\s*[+-]?[0-9:.]+\s*(?:,|\s(?=with))\s*",
    re.I,
)
OBSERVATION_START = re.compile(
    r"\bobservation\s+(?:started|began)\s+(?:at|on)\s+"
    r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})?)"
    r"(?:\s*\((UTC)\s*(?:\)|,[^()\r\n]{1,120}\)))?",
    re.I,
)
NET_EXPOSURE = re.compile(
    r"\bnet exposure(?: time)?\s*(?:of|[:=])\s*([0-9]{1,9}(?:\.[0-9]{1,9})?)\s*(ks|s)\b",
    re.I,
)
SIGNIFICANCE = re.compile(
    rf"\b(?:detection|image) significance\s*(?:of|[:=])\s*({NUMBER})\s*(?:sigma\b|σ)",
    re.I,
)
SIGNAL_TO_NOISE = re.compile(
    r"\b(?:S\s*/\s*N|signal[- ]to[- ]noise(?: ratio)?)\s*(?:of|[:=])?\s*"
    rf"(?P<approx>approximately|about|around|~|≈)?\s*(?P<value>{NUMBER})(?![\d:]|\.\d|\s*(?:sigma\b|σ))",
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
) -> tuple[ReportedAlertPosition | None, AlertUncertainty | None]:
    matches = list(POSITION.finditer(body))
    if len(matches) != 1:
        return None, None
    match = matches[0]
    ra, dec = float(match["ra"]), float(match["dec"])
    frames = {match[key].upper() for key in ("ra_frame", "dec_frame", "frame") if match[key]}
    if (
        not (0 <= ra < 360 and -90 <= dec <= 90)
        or len(frames) > 1
        or (not frames and not (match["ra_unit"] and match["dec_unit"]))
    ):
        return None, None
    label = next(iter(frames), None)
    position = ReportedAlertPosition(
        ra_deg=ra, dec_deg=dec,
        frame="ICRS" if label == "ICRS" else "FK5_J2000" if label == "J2000" else None,
    )
    tail = SEXAGESIMAL_REPEAT.sub("", body[match.end():], count=1)
    radius = RADIUS.match(tail.lstrip(" ,;\t\r\n"))
    if radius is None or float(radius["value"]) < 0:
        return position, None
    qualifier = radius["qualifier"]
    if not (radius["radius_label"] or radius["in_radius"] or re.search(r"\bradius\b", qualifier, re.I)):
        return position, None
    unit = cast(Literal["deg", "arcmin", "arcsec"], radius["unit"].lower())
    confidence = re.search(
        r"\b(100|[0-9]{1,2}(?:\.[0-9]+)?)\s*%\s*(?:C\.?L\.?|confidence)\b",
        qualifier,
        re.I,
    )
    systematic = (
        True if re.search(r"\bstatistical and systematic\b", qualifier, re.I) else None
    )
    scale = {"deg": 3600, "arcmin": 60, "arcsec": 1}[unit]
    return position, AlertUncertainty(
        radius_arcsec=float(radius["value"]) * scale,
        reported_radius=float(radius["value"]),
        reported_unit=unit,
        containment_probability=float(confidence[1]) / 100 if confidence else None,
        systematic_included=systematic,
        reported_qualifier=qualifier,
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


def _observation_details(body: str) -> tuple[Epoch | None, NativeQuantity | None]:
    starts = set(OBSERVATION_START.findall(body))
    start = None
    if len(starts) == 1:
        raw, scale = starts.pop()
        value = raw.replace(" ", "T")
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            pass
        else:
            if scale or stamp.utcoffset() == timedelta(0):
                start = _epoch(value if stamp.tzinfo else value + "Z")
            else:
                start = Epoch(value=value, format="iso", scale=None)
    exposures = {(float(value), unit.lower()) for value, unit in NET_EXPOSURE.findall(body)}
    if len(exposures) == 1:
        value, unit = exposures.pop()
        return start, NativeQuantity(value=value, unit=unit)
    return start, None


def _signal_to_noise(body: str) -> ReportedSignalToNoise | None:
    reported = {
        (float(match["value"]), bool(match["approx"]))
        for match in SIGNAL_TO_NOISE.finditer(body)
    }
    if len(reported) != 1:
        return None
    value, approximate = reported.pop()
    return ReportedSignalToNoise(value=value, approximate=approximate) if value >= 0 else None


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
    start, exposure = _observation_details(body)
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
        observation_start=start,
        net_exposure=exposure,
        signal_to_noise=_signal_to_noise(body),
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
                detail=(
                    "No verified native FXT alert endpoint, access contract or response schema. "
                    "Use source gcn for published FXT Circulars."
                ),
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
