"""Bounded, read-only exact-identifier and ICRS cone queries to SIMBAD TAP."""

import hashlib
import json
import math
import time
from datetime import UTC, datetime
from http.client import HTTPException, IncompleteRead
from typing import Annotated, Literal
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

from pydantic import Field

from ep_mcp.models import ProviderOutcome, Record, Text

ENDPOINT = "https://simbad.idia.ac.za/simbad/sim-tap/sync"
COLUMNS = (
    "oid",
    "main_id",
    "ra",
    "dec",
    "otype",
    "coo_bibcode",
    "sp_type",
    "sp_bibcode",
    "morph_type",
    "morph_bibcode",
)
BYTE_LIMIT = 1_000_000


class SimbadMatch(Record):
    """A catalogue entry. References apply only to their named attributes."""

    oid: Annotated[int, Field(strict=True, gt=0)]
    main_id: Text
    matched_id: Text | None = None
    ra: Annotated[float, Field(ge=0, lt=360, strict=True)] | None
    dec: Annotated[float, Field(ge=-90, le=90, strict=True)] | None
    otype: str | None
    coo_bibcode: str | None
    sp_type: str | None
    sp_bibcode: str | None
    morph_type: str | None
    morph_bibcode: str | None
    separation_arcsec: float | None = None


class SimbadResult(ProviderOutcome):
    provider: Literal["SIMBAD"] = "SIMBAD"
    endpoint: str = ENDPOINT
    coordinate_frame: Literal["ICRS"] = "ICRS"
    coordinate_unit: Literal["deg"] = "deg"
    coordinate_epoch: Literal["J2000"] = "J2000"
    retrieved_at: datetime | None = None
    response_sha256: str | None = None
    failure_kind: Literal["network", "service", "incomplete"] | None = None
    matches: list[SimbadMatch] = Field(default_factory=list)


class ServiceError(Exception):
    """TAP reported an error inside an HTTP success response."""


def _fetch(url: str, timeout: float) -> bytes:
    with urlopen(url, timeout=timeout) as response:
        data: bytes = response.read(BYTE_LIMIT + 1)
        length = response.headers.get("Content-Length")
        if len(data) > BYTE_LIMIT or (length and int(length) != len(data)):
            raise ValueError("oversized or incomplete TAP body")
        return data


def _separation(ra: float, dec: float, center: tuple[float, float]) -> float:
    """Great-circle angle in arcseconds using the haversine formula."""
    delta_ra = math.radians(ra - center[0])
    lat, origin = math.radians(dec), math.radians(center[1])
    h = (
        math.sin((lat - origin) / 2) ** 2
        + math.cos(lat) * math.cos(origin) * math.sin(delta_ra / 2) ** 2
    )
    return 7200 * math.degrees(math.asin(math.sqrt(max(0.0, min(1.0, h)))))


class SimbadProvider:
    """Use one named mirror, at most 100 rows and one transient retry."""

    def __init__(self, *, limit: int = 50, timeout: float = 15, retries: int = 1):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be 1 through 100")
        if not 0 < timeout <= 60 or type(retries) is not int or retries not in (0, 1):
            raise ValueError(
                "expected timeout in (0, 60] seconds and zero or one retry"
            )
        self.limit, self.timeout, self.retries = limit, timeout, retries

    def resolve_name(self, name: str) -> SimbadResult:
        result = SimbadResult(
            operation="resolve_name", query={}, status="invalid_input"
        )
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 256
            or not name.isprintable()
        ):
            result.detail = (
                "expected a printable identifier of 1 through 256 characters"
            )
            return result
        name = name.strip()
        result.query["name"] = name
        literal = name.replace("'", "''")
        return self._query(
            result,
            ", i.id AS matched_id",
            f" JOIN ident AS i ON b.oid=i.oidref WHERE i.id='{literal}'",
            None,
        )

    def cone_search(
        self, ra_deg: float, dec_deg: float, radius_deg: float
    ) -> SimbadResult:
        result = SimbadResult(operation="cone_search", query={}, status="invalid_input")
        if not all(
            type(x) in (float, int) for x in (ra_deg, dec_deg, radius_deg)
        ) or not (0 <= ra_deg < 360 and -90 <= dec_deg <= 90 and 0 < radius_deg <= 1):
            result.detail = (
                "expected ICRS RA [0,360), Dec [-90,90], radius (0,1] degrees"
            )
            return result
        result.query.update(ra_deg=ra_deg, dec_deg=dec_deg, radius_deg=radius_deg)
        where = (
            " WHERE CONTAINS(POINT('ICRS', b.ra, b.dec), "
            f"CIRCLE('ICRS', {ra_deg}, {dec_deg}, {radius_deg}))=1"
        )
        return self._query(result, "", where, (ra_deg, dec_deg))

    def _query(
        self,
        result: SimbadResult,
        extra: str,
        clause: str,
        center: tuple[float, float] | None,
    ) -> SimbadResult:
        columns = ", ".join("b." + c for c in COLUMNS)
        query = f"SELECT TOP {self.limit + 1} {columns}{extra} FROM basic AS b{clause}"
        result.query.update(adql=query, maxrec=self.limit + 1)
        url = (
            ENDPOINT
            + "?"
            + urlencode(
                dict(
                    REQUEST="doQuery",
                    LANG="ADQL",
                    FORMAT="json",
                    MAXREC=self.limit + 1,
                    QUERY=query,
                )
            )
        )
        for attempt in range(self.retries + 1):
            try:
                data = _fetch(url, self.timeout)
                result.retrieved_at = datetime.now(UTC)
                result.response_sha256 = hashlib.sha256(data).hexdigest()
                self._parse(data, result, center)
                return result
            except HTTPError as exc:
                exc.close()
                result.failure_kind = "service"
                result.detail = f"TAP HTTP {exc.code}"
                retry = exc.code in (408, 429, 500, 502, 503, 504)
            except ServiceError as exc:
                result.failure_kind, result.detail, retry = "service", str(exc), False
            except (ValueError, IncompleteRead, ElementTree.ParseError) as exc:
                result.status, result.failure_kind = "partial", "incomplete"
                result.detail = f"Incomplete TAP response: {exc}"
                result.retryable = False
                return result
            except (OSError, HTTPException) as exc:
                result.failure_kind, result.detail, retry = (
                    "network",
                    type(exc).__name__,
                    True,
                )
            result.status, result.retryable = "unavailable", retry
            if not retry or attempt == self.retries:
                break
            time.sleep(1)
        return result

    def _parse(
        self, data: bytes, result: SimbadResult, center: tuple[float, float] | None
    ) -> None:
        if data.lstrip().startswith(b"<"):
            root = ElementTree.fromstring(data)
            for info in root.iterfind(".//{*}INFO"):
                if info.get("name") == "QUERY_STATUS" and info.get("value") == "ERROR":
                    raise ServiceError((info.text or "TAP query error")[:500])
            raise ValueError("expected TAP JSON")
        body = json.loads(data)
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("metadata"), list)
            or not isinstance(body.get("data"), list)
        ):
            raise ValueError("missing column metadata or row array")
        names = []
        for col in body["metadata"]:
            if not isinstance(col, dict) or not isinstance(col.get("name"), str):
                raise ValueError("invalid column metadata")
            name = col["name"].lower()
            if name in ("ra", "dec") and col.get("unit") != "deg":
                raise ValueError(f"unexpected {name} unit")
            if name in ("ra", "dec") and "utype" in col:
                utype = str(col["utype"])
                if "CS.spaceSys=ICRS " not in utype or "CT.epoch=J2000]" not in utype:
                    raise ValueError(f"unexpected {name} frame or epoch")
            names.append(name)
        required = set(COLUMNS)
        if center is None:
            required.add("matched_id")
        if set(names) != required or len(names) != len(required):
            raise ValueError("unexpected column set")
        rows = body["data"]
        rejected = 0
        for values in rows[: self.limit]:
            if not isinstance(values, list) or len(values) != len(names):
                rejected += 1
                continue
            try:
                match = SimbadMatch.model_validate(dict(zip(names, values)))
                if center:
                    if match.ra is None or match.dec is None:
                        raise ValueError("cone row lacks coordinates")
                    match.separation_arcsec = _separation(match.ra, match.dec, center)
                    radius = result.query["radius_deg"]
                    if (
                        isinstance(radius, (int, float))
                        and match.separation_arcsec > radius * 3600 + 1e-8
                    ):
                        raise ValueError("row falls outside requested cone")
                elif match.matched_id is None:
                    raise ValueError("name lookup lacks matched identifier")
            except ValueError:
                rejected += 1
                continue
            result.matches.append(match)
        result.failure_kind = None
        result.detail = None
        result.retryable = False
        if rejected or len(rows) > self.limit:
            result.status, result.failure_kind = "partial", "incomplete"
            result.detail = f"Rejected rows: {rejected}. Row limit exceeded: {len(rows) > self.limit}."
        else:
            result.status = "ok" if rows else "empty"
