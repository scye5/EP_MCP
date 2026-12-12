"""Bounded, read-only exact-identifier and ICRS cone queries to SIMBAD TAP."""

import hashlib
import json
import math
import time
from datetime import UTC, datetime
from http.client import HTTPException, IncompleteRead
from typing import Annotated, Literal, Self
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

import httpx
from pydantic import Field, JsonValue
from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy

from ep_mcp.models import Localization, Provenance, ProviderOutcome, Record, Text
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    ProviderCapabilities,
)
from ep_mcp.services.coordinates import radius_in, transform
from uuid import uuid4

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
ELLIPSE_UNITS = {"coo_err_maj": "mas", "coo_err_min": "mas", "coo_err_angle": "deg"}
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
    coo_err_maj: Annotated[float, Field(ge=0)] | None = None
    coo_err_min: Annotated[float, Field(ge=0)] | None = None
    coo_err_angle: float | None = None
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
    truncated: bool = False
    rejected_rows: int = 0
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

    def __init__(
        self,
        *,
        limit: int = 50,
        timeout: float = 15,
        retries: int = 1,
        include_errors: bool = False,
    ):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be 1 through 100")
        if not 0 < timeout <= 60 or type(retries) is not int or retries not in (0, 1):
            raise ValueError(
                "expected timeout in (0, 60] seconds and zero or one retry"
            )
        self.columns = COLUMNS + tuple(ELLIPSE_UNITS) if include_errors else COLUMNS
        self.limit, self.timeout, self.retries = limit, timeout, retries

    def resolve_name(self, name: str) -> SimbadResult:
        return self._query(self._name_request(name), None)

    def _name_request(self, name: str) -> SimbadResult:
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
        return self._prepare(
            result,
            ", i.id AS matched_id",
            f" JOIN ident AS i ON b.oid=i.oidref WHERE i.id='{literal}'",
        )

    def cone_search(
        self, ra_deg: float, dec_deg: float, radius_deg: float
    ) -> SimbadResult:
        return self._query(
            self._cone_request(ra_deg, dec_deg, radius_deg), (ra_deg, dec_deg)
        )

    def _cone_request(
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
        return self._prepare(result, "", where)

    def _prepare(
        self,
        result: SimbadResult,
        extra: str,
        clause: str,
    ) -> SimbadResult:
        columns = ", ".join("b." + c for c in self.columns)
        query = f"SELECT TOP {self.limit + 1} {columns}{extra} FROM basic AS b{clause}"
        result.query.update(adql=query, maxrec=self.limit + 1)
        return result

    @staticmethod
    def _params(result: SimbadResult) -> dict[str, str]:
        return dict(
            REQUEST="doQuery",
            LANG="ADQL",
            FORMAT="json",
            MAXREC=str(result.query["maxrec"]),
            QUERY=str(result.query["adql"]),
        )

    def _query(
        self, result: SimbadResult, center: tuple[float, float] | None
    ) -> SimbadResult:
        if "adql" not in result.query:
            return result
        url = ENDPOINT + "?" + urlencode(self._params(result))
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
            if name in ELLIPSE_UNITS and col.get("unit") != ELLIPSE_UNITS[name]:
                raise ValueError(f"unexpected {name} unit")
            if name in ("ra", "dec") and col.get("unit") != "deg":
                raise ValueError(f"unexpected {name} unit")
            if name in ("ra", "dec") and "utype" in col:
                utype = str(col["utype"])
                if "CS.spaceSys=ICRS " not in utype or "CT.epoch=J2000]" not in utype:
                    raise ValueError(f"unexpected {name} frame or epoch")
            names.append(name)
        required = set(self.columns)
        if result.query.get("sort_key") == "cone_sort":
            required.add("cone_sort")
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
                fields = dict(zip(names, values))
                if "cone_sort" in fields and (
                    type(fields["cone_sort"]) is not int
                    or fields.pop("cone_sort") != fields["oid"]
                ):
                    raise ValueError("SIMBAD cone sort key differs from OID")
                match = SimbadMatch.model_validate(fields)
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
        result.truncated = len(rows) > self.limit
        result.rejected_rows = rejected
        if rejected or result.truncated:
            result.status, result.failure_kind = "partial", "incomplete"
            result.detail = f"Rejected rows: {rejected}. Row limit exceeded: {len(rows) > self.limit}."
        else:
            result.status = "ok" if rows else "empty"


class AsyncSimbadProvider:
    """Shared catalogue interface over the bounded SIMBAD TAP client."""

    def __init__(
        self,
        *,
        limit: int = 50,
        page_size: int | None = None,
        mirror: Literal["idia", "harvard"] = "idia",
        policy: HttpPolicy | None = None,
        fallback: Self | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be 1 through 500")
        if page_size is not None and (
            type(page_size) is not int or not 1 <= page_size <= min(100, limit)
        ):
            raise ValueError("page_size must be 1 through 100 and within the total limit")
        self.limit = limit
        self.fallback = fallback
        self.client = SimbadProvider(limit=page_size or min(100, limit), include_errors=True)
        self.endpoint = (
            ENDPOINT
            if mirror == "idia"
            else "https://simbad.cfa.harvard.edu/simbad/sim-tap/sync"
        )
        self.http = ArchiveHTTP(
            self.endpoint.rsplit("/", 1)[0],
            (policy or HttpPolicy(retries=1)).model_copy(update={"max_bytes": BYTE_LIMIT}),
            transport=transport,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.http.__aexit__(*args)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider="SIMBAD",
            operations=("cone_search", "resolve_name"),
            supported_frames=("ICRS", "FK5_J2000"),
            max_rows=self.limit,
            max_radius_deg=1,
        )

    async def cone_search(self, region: Cone) -> ArchiveQueryResult[Counterpart]:
        """Retry a transient first-page failure on the supplied mirror."""
        primary = await self._cone_search(region)
        fallback = self.fallback
        if (
            fallback is None
            or primary.outcome.status != "unavailable"
            or not primary.outcome.retryable
        ):
            return primary
        result = await fallback._cone_search(region)
        result.outcome.query["mirror_attempts"] = [
            {
                "endpoint": attempt.endpoint,
                "status": attempt.outcome.status,
                "detail": attempt.outcome.detail,
            }
            for attempt in (primary, result)
        ]
        return result

    async def _cone_search(self, region: Cone) -> ArchiveQueryResult[Counterpart]:
        pos = transform(region.center, "ICRS")
        native = self.client._cone_request(
            pos.ra_deg, pos.dec_deg, radius_in(region, "deg")
        )
        center = (pos.ra_deg, pos.dec_deg)
        if "adql" not in native.query:
            return self._result(native)
        base = str(native.query["adql"])
        paged = self.client.limit < self.limit
        if paged:
            # The plain OID sort can time out on narrow cones at both mirrors.
            base = base.replace("b.oid,", "b.oid, b.oid + 0 AS cone_sort,", 1)
            native.query["sort_key"] = "cone_sort"
            native.query["adql"] = f"{base} ORDER BY cone_sort"
        result = await self._execute(native, center)
        result.pagination_supported = True
        indexed = {int(item.provenance[0].record_id): item for item in result.items}
        seen = set(indexed)
        result.items = [indexed[key] for key in sorted(indexed)]
        continuations: list[JsonValue] = []
        while paged and result.truncated and seen and len(result.items) < self.limit:
            cursor = max(seen)
            page = self.client._cone_request(
                pos.ra_deg, pos.dec_deg, radius_in(region, "deg")
            )
            page.query["adql"] = f"{base} AND b.oid > {cursor} ORDER BY cone_sort"
            page.query["sort_key"] = "cone_sort"
            response = await self._execute(page, center)
            result.evidence += response.evidence
            result.warnings += response.warnings
            continuations.append(page.query["adql"])
            result.outcome.query["continuations"] = continuations
            fresh = []
            for item in response.items:
                oid = int(item.provenance[0].record_id)
                if oid > cursor and oid not in seen:
                    seen.add(oid)
                    fresh.append(item)
                elif oid not in seen:
                    result.warnings += (
                        "SIMBAD returned an out-of-order continuation row",
                    )
            capacity = self.limit - len(result.items)
            result.items.extend(fresh[:capacity])
            if response.outcome.status not in ("ok", "empty", "partial") or (
                response.outcome.status == "partial" and not response.truncated
            ):
                result.warnings += (
                    response.outcome.detail or "Incomplete SIMBAD page",
                )
                break
            result.truncated = response.truncated or len(fresh) > capacity
            if response.truncated and not fresh:
                result.warnings += ("SIMBAD continuation did not advance",)
                break
        if result.items and not result.truncated and not result.warnings:
            result.outcome.status, result.outcome.detail = "ok", None
        return result

    async def resolve_name(self, name: str) -> ArchiveQueryResult[Counterpart]:
        return await self._execute(self.client._name_request(name), None)

    async def _execute(
        self, native: SimbadResult, center: tuple[float, float] | None
    ) -> ArchiveQueryResult[Counterpart]:
        native.endpoint = self.endpoint
        if "adql" in native.query:
            try:
                data = await self.http.get("sync", self.client._params(native))
                native.retrieved_at = datetime.now(UTC)
                native.response_sha256 = hashlib.sha256(data).hexdigest()
                self.client._parse(data, native, center)
            except ArchiveHTTPError as exc:
                native.status = "unavailable"
                native.retryable = exc.retryable
                native.detail = f"{exc.kind} (HTTP {exc.status})"
            except ServiceError as exc:
                native.status = "unavailable"
                native.detail = str(exc)
            except (ValueError, ElementTree.ParseError) as exc:
                native.status = "partial"
                native.detail = f"Incomplete TAP response: {exc}"
        return self._result(native)

    def _result(self, native: SimbadResult) -> ArchiveQueryResult[Counterpart]:
        outcome = ProviderOutcome.model_validate(
            native.model_dump(include=set(ProviderOutcome.model_fields))
        )
        result = ArchiveQueryResult[Counterpart](
            request_id=str(uuid4()),
            outcome=outcome,
            truncated=native.truncated,
            endpoint=self.endpoint,
            query_limit=self.client.limit
            if native.operation == "resolve_name"
            else self.limit,
            warnings=(f"Rejected {native.rejected_rows} SIMBAD rows",)
            if native.rejected_rows
            else (),
        )
        if native.retrieved_at and native.response_sha256:
            evidence = Provenance(
                provider="SIMBAD",
                evidence_id="sha256:" + native.response_sha256,
                record_id="TAP",
                source_url=native.endpoint
                + "?"
                + urlencode(self.client._params(native)),
                retrieved_at=native.retrieved_at,
                response_sha256=native.response_sha256,
                field_locator="data",
                extraction_method="SIMBAD TAP JSON",
            )
            result.evidence = (evidence,)
            for row in native.matches:
                loc = (
                    Localization(
                        ra_deg=row.ra,
                        dec_deg=row.dec,
                        original={
                            "frame": "ICRS",
                            "unit": "deg",
                            "coo_err_maj": row.coo_err_maj,
                            "coo_err_min": row.coo_err_min,
                            "coo_err_angle": row.coo_err_angle,
                            "error_units": dict(ELLIPSE_UNITS),
                        },
                    )
                    if row.ra is not None and row.dec is not None
                    else None
                )
                result.items.append(
                    Counterpart(
                        name=row.main_id,
                        object_type=row.otype,
                        localization=loc,
                        separation_arcsec=row.separation_arcsec,
                        original=row.model_dump(mode="json"),
                        provenance=[
                            evidence.model_copy(
                                update={
                                    "record_id": str(row.oid),
                                    "field_locator": f"oid={row.oid}",
                                }
                            )
                        ],
                    )
                )
        return result
