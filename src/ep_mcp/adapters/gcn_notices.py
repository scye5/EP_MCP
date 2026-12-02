"""Bounded trigger-time discovery in verified GCN Classic burst indices."""

import hashlib
import re
from datetime import UTC, datetime
from typing import Literal, Self
from uuid import uuid4

import httpx

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Epoch, Localization, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    EquatorialPosition,
    EventRecord,
    ProviderCapabilities,
    TimeWindow,
)
from ep_mcp.services.coordinates import transform

BASE = "https://gcn.gsfc.nasa.gov"
INDEX = {
    "fermi": "fermi_grbs.html",
    "swift": "swift_grbs.html",
    "integral": "integral_grbs.html",
}
BUDGET = 65536


def _source(path: str, raw: bytes, record: str, locator: str) -> Provenance:
    digest = hashlib.sha256(raw).hexdigest()
    return Provenance(
        provider="GCN Classic",
        evidence_id=f"{digest}:{record}",
        record_id=record,
        source_url=f"{BASE}/{path}",
        response_sha256=digest,
        retrieved_at=datetime.now(UTC),
        extraction_method="bounded Classic archive GET",
        field_locator=locator,
    )


def classic_burst_localization(block: str) -> Localization | None:
    coords = [
        re.search(rf"^{field}:\s*([+-]?[0-9.]+)d[^\n]*\(J2000\)", block, re.M)
        for field in ("GRB_RA", "GRB_DEC")
    ]
    ra, dec = coords
    if not ra or not dec:
        return None
    native = EquatorialPosition(
        ra_deg=float(ra[1]), dec_deg=float(dec[1]), frame="FK5_J2000"
    )
    center = transform(native, "ICRS")
    err = re.search(
        r"^GRB_ERROR:\s*([0-9.]+)\s*\[(deg|arcmin|arcsec),? radius, ([^\]]+)\]",
        block,
        re.M,
    )
    radius = (
        float(err[1]) * {"deg": 3600, "arcmin": 60, "arcsec": 1}[err[2]]
        if err
        else None
    )
    return Localization(
        ra_deg=center.ra_deg,
        dec_deg=center.dec_deg,
        radius_arcsec=radius if radius and radius > 0 else None,
        error_components=err[3] if err else None,
        original={
            "position": native.model_dump(mode="json"),
            "GRB_ERROR": err[0] if err else None,
        },
    )


class ClassicNoticeProvider:
    """One page of linked trigger files; coverage outside the index prefix is unknown."""

    def __init__(
        self,
        mission: Literal["fermi", "swift", "integral"],
        *,
        limit: int = 5,
        transport: httpx.AsyncBaseTransport | None = None,
        policy: HttpPolicy | None = None,
    ):
        if mission not in INDEX or not 1 <= limit <= 20:
            raise ValueError("unsupported index or trigger page size")
        self.mission = mission
        self.limit = limit
        self.http = ArchiveHTTP(
            BASE, policy or HttpPolicy(max_bytes=262144), transport=transport
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.http.__aexit__(*args)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=f"GCN Classic {self.mission}",
            operations=("search_events",),
            limitations=("UTC burst trigger times; bounded archive index prefix",),
        )

    async def search_events(
        self,
        window: TimeWindow | None = None,
        *,
        name: str | None = None,
        cursor: str | None = None,
    ) -> ArchiveQueryResult[EventRecord]:
        """Use the index trigger column, with optional exact mission trigger number."""
        result = ArchiveQueryResult[EventRecord](
            request_id=str(uuid4()),
            query_limit=self.limit,
            pagination_supported=True,
            endpoint=BASE + "/" + INDEX[self.mission],
            outcome=ProviderOutcome(
                provider=self.capabilities().provider,
                operation="search_events",
                status="invalid_input",
                query={
                    "window": window.model_dump(mode="json") if window else None,
                    "trigger": name,
                    "time_basis": "index trigger UTC",
                    "limit": self.limit,
                },
            ),
        )
        if window is None and not (name and re.fullmatch(r"[0-9]+", name)):
            result.outcome.detail = "supply a UTC window or a trigger number"
            return result
        warnings = []
        path = INDEX[self.mission]
        try:
            raw = await self.http.get(path, prefix_bytes=BUDGET)
            html = raw.decode("latin1")
            pattern = rf'<td>\s*<a href=["\x27]?other/([0-9]+)\.{self.mission}["\x27]?[^>]*>\d+(?:,\d+)?</a></td>\s*<td[^>]*>([0-9/]+)</td>\s*<td[^>]*>([0-9:.]+)</td>'
            triggers: dict[str, datetime] = {}
            rows = re.findall(pattern, html, re.I)
            if not rows:
                raise ValueError("no recognizable trigger index rows")
            for identifier, date, clock in rows:
                stamp = datetime.fromisoformat(
                    "20" + date.replace("/", "-") + "T" + clock
                ).replace(tzinfo=UTC)
                if (not window or window.start <= stamp <= window.end) and (
                    name is None or identifier == name
                ):
                    triggers.setdefault(identifier, stamp)
            index_source = _source(path, raw, path, "trigger index prefix")
            result.evidence = (index_source,)
            key = hashlib.sha256(
                (
                    str(result.outcome.query)
                    + self.mission
                    + str(index_source.response_sha256)
                ).encode()
            ).hexdigest()
            offset = 0
            if cursor:
                match = re.fullmatch(key + r":(\d{1,8})", cursor)
                if not match:
                    result.outcome.detail = "invalid cursor or changed index"
                    return result
                offset = int(match[1])
            selected = list(triggers.items())[offset : offset + self.limit]
            if offset + self.limit < len(triggers):
                result.next_cursor = f"{key}:{offset + self.limit}"
            result.truncated = bool(result.next_cursor) or len(raw) == BUDGET
            if len(raw) == BUDGET:
                warnings.append(
                    "Index byte limit reached; older or later-issued records may be absent"
                )
        except (ArchiveHTTPError, ValueError) as exc:
            result.outcome.status = "unavailable"
            result.outcome.detail = str(exc)
            return result
        for identifier, stamp in selected:
            path = f"other/{identifier}.{self.mission}"
            try:
                data = await self.http.get(path)
                blocks = [
                    b.strip()
                    for b in re.split(r"^/{8,}\s*$", data.decode("latin1"), flags=re.M)
                    if b.strip()
                ]
                if not blocks:
                    raise ValueError("empty notice file")
                for n, block in enumerate(blocks, 1):
                    kind = re.search(r"^NOTICE_TYPE:[ \t]*(.+)$", block, re.M)
                    number = re.search(r"^TRIGGER_NUM:[ \t]*(\d+)\b", block, re.M)
                    if not kind or not number or number[1] != identifier:
                        warnings.append(f"Unrecognized {path} block {n}")
                        continue
                    record = f"{self.mission}:{identifier}:{n}"
                    result.items.append(
                        EventRecord(
                            name=f"{self.mission} trigger {identifier}",
                            event_type=kind[1].strip(),
                            epoch=Epoch(
                                value=stamp.isoformat(), format="iso", scale="UTC"
                            ),
                            localization=classic_burst_localization(block),
                            qualification="Indexed trigger epoch; each notice is a separate report",
                            original={
                                "mission": self.mission,
                                "trigger": identifier,
                                "notice": block,
                            },
                            provenance=[
                                _source(path, data, record, f"notice block {n}"),
                                index_source,
                            ],
                        )
                    )
            except (ArchiveHTTPError, ValueError) as exc:
                warnings.append(f"{path}: {exc}")
        result.warnings = tuple(warnings)
        result.outcome.status = (
            "partial"
            if result.truncated or warnings
            else ("ok" if result.items else "empty")
        )
        return result
