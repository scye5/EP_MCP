"""Read-only Gaia DR3 TAP queries with release-specific identifier resolution."""

import asyncio
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal, Self
from urllib.parse import urlencode
from uuid import uuid4
from xml.etree import ElementTree as ET

import httpx
from pydantic import JsonValue

from ep_mcp.adapters.http import (
    ArchiveHTTP,
    ArchiveHTTPError,
    ArchiveResponseFormatError,
    HttpPolicy,
)
from ep_mcp.adapters.simbad import ENDPOINT as SIMBAD
from ep_mcp.models import Epoch, Localization, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    CatalogueSourceCount,
    Cone,
    Counterpart,
    EquatorialPosition,
    ProviderCapabilities,
)
from ep_mcp.services.coordinates import (
    propagate_transverse_motion,
    radius_in,
    separation_arcsec,
    transform,
)
from ep_mcp.models.screening import GAIA_DENSITY_G_LIMIT

ESA = "https://gea.esac.esa.int/tap-server/tap/sync"
AIP = "https://gaia.aip.de/tap/sync"
DISTANCE = "https://doi.org/10.3847/1538-3881/abd806"
CATALOGUE = "https://doi.org/10.1051/0004-6361/202243940"
UNITS = {
    "source_id": "",
    "ref_epoch": "yr",
    "ra": "deg",
    "dec": "deg",
    "parallax": "mas",
    "parallax_error": "mas",
    "pmra": "mas/yr",
    "pmdec": "mas/yr",
    "phot_g_mean_mag": "mag",
    "bp_rp": "mag",
    "ruwe": "",
    "classprob_dsc_combmod_star": "",
    "classprob_dsc_combmod_galaxy": "",
    "classprob_dsc_combmod_quasar": "",
    "best_class_name": "",
    "r_med_geo": "pc",
    "r_lo_geo": "pc",
    "r_hi_geo": "pc",
}
SELECT = ", ".join(
    ("a." if key == "best_class_name" else "d." if key.startswith("r_") else "g.") + key
    for key in UNITS
)
AIP_TABLES = (
    "gaiadr3.gaia_source AS g LEFT OUTER JOIN gaiadr3.vari_classifier_result AS a "
    "ON a.source_id=g.source_id"
)
TABLES = (
    AIP_TABLES + " LEFT OUTER JOIN external.gaiaedr3_distance AS d "
    "ON d.source_id=g.source_id"
)
AIP_UNITS = {key: value for key, value in UNITS.items() if not key.startswith("r_")}
AIP_UNITS.update(
    pmra="mas.yr**-1",
    pmdec="mas.yr**-1",
    ra_error="mas",
    dec_error="mas",
    ra_dec_corr="",
)
AIP_MOTION_UNITS = dict(
    AIP_UNITS,
    pmra_error="mas.yr**-1",
    pmdec_error="mas.yr**-1",
    ra_pmra_corr="",
    ra_pmdec_corr="",
    dec_pmra_corr="",
    dec_pmdec_corr="",
    pmra_pmdec_corr="",
)

Result = ArchiveQueryResult[Counterpart]
CountResult = ArchiveQueryResult[CatalogueSourceCount]
SCREENING_UNITS = {
    key: AIP_MOTION_UNITS[key]
    for key in (
        "source_id", "ref_epoch", "ra", "dec", "parallax", "parallax_error",
        "phot_g_mean_mag", "bp_rp", "ruwe", "pmra", "pmdec", "ra_error", "dec_error",
        "pmra_error", "pmdec_error", "ra_dec_corr", "ra_pmra_corr", "ra_pmdec_corr",
        "dec_pmra_corr", "dec_pmdec_corr", "pmra_pmdec_corr",
    )
}
SCREENING_SELECTION = (
    f"g.phot_g_mean_mag <= {GAIA_DENSITY_G_LIMIT} AND "
    + " AND ".join(f"g.{key} IS NOT NULL" for key in SCREENING_UNITS
                   if key in {"pmra", "pmdec"} or key.endswith(("_error", "_corr"))
                   and key != "parallax_error")
)


@dataclass(frozen=True)
class Row:
    values: dict[str, str | None]
    units: dict[str, str]


class TapServiceError(Exception):
    """A TAP QUERY_STATUS error."""


def _rows(data: bytes, units: dict[str, str]) -> tuple[list[Row], bool]:
    if re.search(rb"<(?:!doctype\s+html|html)\b", data[:1024], re.I):
        raise ArchiveResponseFormatError("Received HTML instead of a TAP result.")
    root = ET.fromstring(data)
    if root.tag.split("}")[-1] != "VOTABLE":
        raise ValueError("expected VOTABLE root")
    resources = root.findall(".//{*}RESOURCE[@type='results']")
    if len(resources) != 1:
        raise ValueError("expected one TAP results resource")
    resource = resources[0]
    statuses = [
        i.get("value") for i in resource.findall("{*}INFO[@name='QUERY_STATUS']")
    ]
    if "ERROR" in statuses:
        raise TapServiceError
    if not statuses or any(s not in ("OK", "OVERFLOW") for s in statuses):
        raise ValueError("missing or unknown TAP status")
    tables = resource.findall("{*}TABLE")
    if len(tables) != 1:
        raise ValueError("expected one result table")
    fields = tables[0].findall("{*}FIELD")
    names = [f.get("name", "").lower() for f in fields]
    if len(names) != len(units) or set(names) != set(units):
        raise ValueError("unexpected result columns")
    reported_units = {
        name: field.get("unit") or "" for name, field in zip(names, fields)
    }
    for name, unit in reported_units.items():
        actual, expected = unit.replace(" ", ""), units[name]
        if actual != expected and not (
            name in ("pmra", "pmdec", "pmra_error", "pmdec_error")
            and {actual, expected} == {"mas/yr", "mas.yr**-1"}
        ):
            raise ValueError(f"unexpected {name} unit")
    body = tables[0].find("{*}DATA/{*}TABLEDATA")
    if body is None:
        raise ValueError("missing TABLEDATA")
    rows = [
        Row(
            dict(zip(names, [c.text for c in tr.findall("{*}TD")], strict=True)),
            reported_units,
        )
        for tr in body.findall("{*}TR")
    ]
    return rows, "OVERFLOW" in statuses


def _source_id(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,19}", value) or not 0 < int(value) < 2**63:
        raise ValueError("invalid Gaia source identifier")
    return int(value)


def _item(
    row: dict[str, str | None],
    evidence: Provenance,
    center: EquatorialPosition | None,
    epoch: float | None,
    *,
    reported_units: dict[str, str] | None = None,
) -> Counterpart:
    if reported_units is None:
        units = AIP_MOTION_UNITS if "ra_error" in row else UNITS
        reported_units = {key: units[key] for key in row}
    sid = _source_id(row["source_id"] or "")
    values = {
        k: float(v) if v is not None else None
        for k, v in row.items()
        if k not in ("source_id", "best_class_name")
    }
    if any(v is not None and not math.isfinite(v) for v in values.values()):
        raise ValueError("nonfinite catalogue value")
    ra, dec, ref = values["ra"], values["dec"], values["ref_epoch"]
    if ra is None or dec is None or ref != 2016.0:
        raise ValueError("invalid DR3 position or reference epoch")
    for k in (
        "ruwe",
        "parallax_error",
        "ra_error",
        "dec_error",
        "pmra_error",
        "pmdec_error",
    ):
        value = values.get(k)
        if value is not None and value < 0:
            raise ValueError(f"negative {k}")
    if any(
        k.endswith("_corr") and v is not None and not -1 <= v <= 1
        for k, v in values.items()
    ):
        raise ValueError("invalid astrometric correlation")
    lo, med, hi = (values.get(k) for k in ("r_lo_geo", "r_med_geo", "r_hi_geo"))
    if any(v is not None for v in (lo, med, hi)) and not (
        lo is not None and med is not None and hi is not None and 0 < lo <= med <= hi
    ):
        raise ValueError("invalid posterior quantiles")
    pos = EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="ICRS")
    loc = Localization(
        ra_deg=ra,
        dec_deg=dec,
        original={"frame": "ICRS", "unit": "deg"},
        reference_epoch=Epoch(value=str(ref), format="jyear", scale="TCB"),
    )
    if epoch is not None and epoch != ref:
        east, north = values["pmra"], values["pmdec"]
        if east is None or north is None:
            raise ValueError("missing proper motion for epoch comparison")
        pos = propagate_transverse_motion(pos, east, north, epoch - ref)
        loc.ra_deg, loc.dec_deg = pos.ra_deg, pos.dec_deg
        loc.reference_epoch = Epoch(value=str(epoch), format="jyear", scale="TCB")
    for key, value in values.items():
        if key.startswith("classprob_") and value is not None and not 0 <= value <= 1:
            raise ValueError("invalid DSC probability")
    label = row.get("best_class_name")
    return Counterpart(
        name=f"Gaia DR3 {sid}",
        aliases=(str(sid),),
        localization=loc,
        object_type=label,
        classifications={"variability": label} if label else {},
        references={
            "catalogue": CATALOGUE,
            **({"geometric_distance": DISTANCE} if "r_med_geo" in row else {}),
        },
        original={
            "source_id": str(sid),
            "best_class_name": label,
            **values,
            "units": reported_units,
        },
        separation_arcsec=separation_arcsec(pos, center) if center else None,
        provenance=[
            evidence.model_copy(
                update={"record_id": str(sid), "field_locator": f"source_id={sid}"}
            )
        ],
    )


class GaiaProvider:
    """Use as an async context manager. Epochs are TCB Julian years."""

    def __init__(
        self,
        *,
        limit: int = 50,
        archive: Literal["esa", "aip"] = "esa",
        fallback_to_aip: bool = False,
        aip_motion_covariance: bool = False,
        page_size: int | None = None,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        cone_timeout: float | None = None,
        screening_async: bool = False,
    ):
        if type(limit) is not int or not 1 <= limit <= 6000:
            raise ValueError("limit must be 1 through 6000")
        if archive not in ("esa", "aip"):
            raise ValueError("unknown Gaia archive")
        if page_size is not None and (
            type(page_size) is not int or not 1 <= page_size <= limit
        ):
            raise ValueError("page_size must be between one and limit")
        self.page_size = page_size or min(limit, 100)
        self.aip_units = AIP_MOTION_UNITS if aip_motion_covariance else AIP_UNITS
        self.fallback = fallback_to_aip and archive == "esa"
        self.policy, self.transport = policy, transport
        self.cone_timeout = cone_timeout
        self.screening_async = screening_async
        self.endpoint = AIP if archive == "aip" else ESA
        self.limit = limit
        self.gaia = ArchiveHTTP(
            self.endpoint.rsplit("/", 1)[0], policy or HttpPolicy(), transport=transport
        )
        self.simbad = ArchiveHTTP(
            SIMBAD.rsplit("/", 1)[0], policy or HttpPolicy(), transport=transport
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.gaia.__aexit__(*args)
        await self.simbad.__aexit__(*args)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider="Gaia",
            release="DR3",
            operations=("resolve_name", "cone_search"),
            max_rows=self.limit,
            max_radius_deg=1,
            supported_frames=("ICRS", "FK5_J2000"),
            limitations=("AIP projection omits geometric distance posteriors",)
            if self.endpoint == AIP
            else (),
        )

    def _result(self, operation: str, query: dict[str, JsonValue]) -> Result:
        return Result(
            request_id=str(uuid4()),
            endpoint=self.endpoint,
            query_limit=self.limit,
            pagination_supported=operation == "cone_search",
            outcome=ProviderOutcome(
                provider="Gaia",
                release="DR3",
                operation=operation,
                query=query,
                status="invalid_input",
            ),
        )

    async def _tap(
        self,
        result: Result | CountResult,
        adql: str,
        alias: bool = False,
        budget: int | None = None,
        *,
        id_page: bool = False,
        units: dict[str, str] | None = None,
    ) -> list[Row] | None:
        endpoint = SIMBAD if alias else self.endpoint
        budget = self.limit if budget is None else budget
        params = dict(
            REQUEST="doQuery",
            LANG="ADQL",
            FORMAT="votable" if alias or self.endpoint == AIP else "votable_plain",
            MAXREC=str(budget + 1),
            QUERY=adql,
        )
        field = "resolver_adql" if alias else "cone_adql" if id_page else "adql"
        result.outcome.query[field] = adql
        try:
            url = endpoint + "?" + urlencode(params)
            request_url = url
            if units is not None and self.screening_async:
                endpoint = ESA.removesuffix("/sync") + "/async"
                result.endpoint = endpoint
                data, url = await self._screening_tap_job(params)
                request_url = endpoint + "?" + urlencode(params | {"PHASE": "RUN"})
            else:
                data = await (self.simbad if alias else self.gaia).get(
                    "sync", params, xml_response=True
                )
            digest = sha256(data).hexdigest()
            result.evidence += (
                Provenance(
                    evidence_id="sha256:" + digest,
                    provider="SIMBAD" if alias else "Gaia",
                    record_id="TAP",
                    source_url=url,
                    release=None if alias else "DR3",
                    field_locator="TABLE",
                    retrieved_at=datetime.now(UTC),
                    response_sha256=digest,
                    request_sha256=sha256(request_url.encode()).hexdigest(),
                    extraction_method="TAP TABLEDATA",
                ),
            )
            rows, overflow = _rows(
                data,
                units if units is not None else {"id": ""}
                if alias
                else {"source_id": ""}
                if id_page
                else (self.aip_units if self.endpoint == AIP else UNITS),
            )
            result.truncated |= overflow or len(rows) > budget
            return rows[:budget]
        except ArchiveHTTPError as exc:
            result.outcome.status = (
                "partial" if exc.kind == "oversize" else "unavailable"
            )
            result.outcome.detail = (
                f"{exc.kind} (HTTP {exc.status}, attempts={exc.attempts})"
            )
            result.outcome.retryable = exc.retryable
        except (ArchiveResponseFormatError, TapServiceError) as exc:
            result.outcome.status, result.outcome.detail = (
                "unavailable",
                str(exc) or "TAP service error",
            )
        except TimeoutError:
            result.outcome.status = "unavailable"
            result.outcome.detail = "Gaia TAP job exceeded the screening deadline."
        except (ValueError, ET.ParseError) as exc:
            result.outcome.status, result.outcome.detail = (
                "partial",
                f"Incomplete TAP response: {exc}",
            )
        result.outcome.detail = f"{endpoint}: {result.outcome.detail}"
        return None

    async def _screening_tap_job(self, params: dict[str, str]) -> tuple[bytes, str]:
        """Read the VOTable for one same-origin ESA UWS job within the request budget."""
        base = ESA.removesuffix("/sync")
        async with asyncio.timeout(self.gaia.policy.total_seconds):
            submission = await self.gaia.submit_tap_job("async", params | {"PHASE": "RUN"})
            location = submission.location or ""
            match = re.fullmatch(re.escape(base) + r"/async/([A-Za-z0-9_-]+)", location)
            if submission.status != 303 or match is None:
                raise TapServiceError("Gaia TAP did not provide a valid same-origin job URL.")
            path = f"async/{match[1]}"
            while True:
                phase = (await self.gaia.get(path + "/phase")).decode("ascii").strip()
                if phase == "COMPLETED":
                    result_path = path + "/results/result"
                    return await self.gaia.get(result_path, xml_response=True), f"{base}/{result_path}"
                if phase not in {"PENDING", "QUEUED", "EXECUTING"}:
                    raise TapServiceError("Gaia TAP screening job did not complete.")
                await asyncio.sleep(1)

    @staticmethod
    def _screening_where(region: Cone) -> str:
        center = transform(region.center, "ICRS")
        radius = radius_in(region, "deg")
        if not 0 < radius <= 1:
            raise ValueError("Gaia screening cone exceeds one degree")
        return (
            "1=CONTAINS(POINT('ICRS',g.ra,g.dec),"
            f"CIRCLE('ICRS',{center.ra_deg},{center.dec_deg},{radius})) "
            f"AND {SCREENING_SELECTION}"
        )

    async def screening_sources(self, region: Cone) -> Result:
        result = self._result("cone_search", {"region": region.model_dump(mode="json")})
        columns = ", ".join(f"g.{key}" for key in SCREENING_UNITS)
        rows = await self._tap(
            result,
            f"SELECT TOP {self.limit + 1} {columns} FROM gaiadr3.gaia_source AS g "
            f"WHERE {self._screening_where(region)}",
            units=SCREENING_UNITS,
        )
        if rows is None:
            return result
        try:
            result.items = [
                _item(row.values, result.evidence[-1], None, None, reported_units=row.units)
                for row in rows
            ]
            if len({item.provenance[0].record_id for item in result.items}) != len(rows):
                raise ValueError("duplicate Gaia source IDs")
        except ValueError as exc:
            result.outcome.status = "partial"
            result.outcome.detail = str(exc)
            return result
        result.outcome.status = "partial" if result.truncated else "ok" if rows else "empty"
        return result

    async def screening_count(self, region: Cone) -> CountResult:
        result = CountResult(
            request_id=str(uuid4()),
            endpoint=self.endpoint,
            query_limit=1,
            outcome=ProviderOutcome(
                provider="Gaia", release="DR3", operation="screening_source_count",
                query={"region": region.model_dump(mode="json")}, status="invalid_input",
            ),
        )
        rows = await self._tap(
            result,
            "SELECT COUNT(*) AS source_count FROM gaiadr3.gaia_source AS g "
            f"WHERE {self._screening_where(region)}",
            budget=1,
            units={"source_count": ""},
        )
        if rows is None:
            return result
        value = rows[0].values["source_count"] if len(rows) == 1 else None
        if result.truncated or value is None or not re.fullmatch(r"[0-9]{1,18}", value):
            result.outcome.status = "partial"
            result.outcome.detail = "Expected one complete Gaia source count."
            return result
        result.items = [CatalogueSourceCount(count=int(value), provenance=list(result.evidence))]
        result.outcome.status = "ok"
        return result

    async def resolve_name(self, name: str) -> Result:
        result = self._result("resolve_name", {})
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 256
            or not name.isprintable()
        ):
            result.outcome.detail = (
                "expected a printable object name (1–256 characters)"
            )
            return result
        name = name.strip()
        result.outcome.query["name"] = name
        direct = re.fullmatch(r"(?:Gaia DR3 )?([0-9]+)", name, re.I)
        try:
            if direct:
                ids = [_source_id(direct[1])]
            else:
                literal = name.replace("'", "''")
                rows = await self._tap(
                    result,
                    f"SELECT TOP {self.limit + 1} b.id FROM ident AS a "
                    "JOIN ident AS b ON a.oidref=b.oidref "
                    f"WHERE a.id='{literal}' AND b.id LIKE 'Gaia DR3 %'",
                    True,
                )
                if rows is None:
                    return result
                ids = [
                    _source_id((r.values["id"] or "").removeprefix("Gaia DR3 "))
                    for r in rows
                ]
                if not ids:
                    result.outcome.status = "partial" if result.truncated else "empty"
                    result.outcome.detail = "No SIMBAD Gaia DR3 cross-identifier"
                    return result
        except ValueError as exc:
            result.outcome.status = "invalid_input" if direct else "partial"
            result.outcome.detail = str(exc)
            return result
        return await self._query(
            result,
            "g.source_id IN (" + ",".join(map(str, ids)) + ")",
            expected_ids=set(ids),
        )

    async def cone_search(
        self,
        region: Cone,
        *,
        epoch_jyear: float | None = None,
        motion_padding_arcsec: float = 0,
    ) -> Result:
        radius = radius_in(region, "deg")
        result = self._result("cone_search", {"region": region.model_dump(mode="json")})
        search_radius = radius + motion_padding_arcsec / 3600
        if not (0 < search_radius <= 1 and motion_padding_arcsec >= 0) or (
            epoch_jyear is not None
            and (
                not math.isfinite(epoch_jyear)
                or (epoch_jyear != 2016 and motion_padding_arcsec == 0)
            )
        ):
            result.outcome.detail = "Expected a finite epoch and a cone within one degree; epoch shifts require positive search padding"
            return result
        center = transform(region.center, "ICRS")
        result.outcome.query.update(
            epoch_jyear=epoch_jyear, motion_padding_arcsec=motion_padding_arcsec
        )
        where = (
            "1=CONTAINS(POINT('ICRS',g.ra,g.dec),"
            f"CIRCLE('ICRS',{center.ra_deg},{center.dec_deg},{search_radius}))"
        )
        return await self._query(result, where, center, epoch_jyear, radius)

    async def _esa_cone_page(
        self, result: Result, where: str, budget: int
    ) -> list[Row] | None:
        """Find IDs spatially, then join only the bounded page of identified sources."""
        rows = await self._tap(
            result,
            f"SELECT TOP {budget + 1} g.source_id FROM gaiadr3.gaia_source AS g "
            f"WHERE {where} ORDER BY g.source_id",
            budget=budget,
            id_page=True,
        )
        if not rows:
            return rows
        try:
            ids = [_source_id(row.values["source_id"] or "") for row in rows]
            has_more = result.truncated
            result.truncated = False
            rows = await self._tap(
                result,
                f"SELECT TOP {len(ids) + 1} {SELECT} FROM {TABLES} "
                f"WHERE g.source_id IN ({', '.join(map(str, ids))}) ORDER BY g.source_id",
                budget=len(ids),
            )
            if rows is None:
                return None
            if (
                result.truncated
                or [_source_id(row.values["source_id"] or "") for row in rows] != ids
            ):
                raise ValueError("Gaia joined rows did not match the cone page IDs")
            result.truncated = has_more
            return rows
        except ValueError as exc:
            result.outcome.status = "partial"
            result.outcome.detail = str(exc)
            return None

    async def _query(
        self,
        result: Result,
        where: str,
        center: EquatorialPosition | None = None,
        epoch: float | None = None,
        radius: float = 0,
        expected_ids: set[int] | None = None,
    ) -> Result:
        projection, tables = (
            (
                ", ".join(
                    ("a." if k == "best_class_name" else "g.") + k
                    for k in self.aip_units
                ),
                AIP_TABLES,
            )
            if self.endpoint == AIP
            else (SELECT, TABLES)
        )
        warnings: list[str] = []
        seen: set[int] = set()
        records: list[tuple[Row, Provenance]] = []
        cursor = 0
        alias_truncated = result.truncated
        deadline = (
            asyncio.get_running_loop().time() + self.cone_timeout
            if center is not None and self.cone_timeout is not None
            else None
        )
        while len(records) < self.limit:
            budget = min(
                self.page_size if center else self.limit, self.limit - len(records)
            )
            condition = f" AND g.source_id > {cursor}" if cursor else ""
            result.truncated = False
            try:
                async with asyncio.timeout_at(deadline):
                    if self.endpoint == ESA and center is not None:
                        rows = await self._esa_cone_page(
                            result, where + condition, budget
                        )
                    else:
                        # AIP's arithmetic sort avoids a scan of the full source-ID index.
                        ordering = "g.source_id + 0" if self.endpoint == AIP else "g.source_id"
                        rows = await self._tap(
                            result,
                            f"SELECT TOP {budget + 1} {projection} FROM {tables} "
                            f"WHERE {where}{condition} ORDER BY {ordering}",
                            budget=budget,
                        )
            except TimeoutError:
                result.outcome.status = "unavailable"
                result.outcome.detail = f"{self.endpoint}: Gaia cone deadline exceeded."
                result.outcome.retryable = True
                rows = None
            if rows is None:
                if self.fallback and not records:
                    primary_detail = result.outcome.detail
                    async with GaiaProvider(
                        archive="aip",
                        aip_motion_covariance=self.aip_units is AIP_MOTION_UNITS,
                        limit=self.limit,
                        page_size=self.page_size,
                        policy=self.policy,
                        transport=self.transport,
                        cone_timeout=self.cone_timeout * 0.3 if self.cone_timeout else None,
                    ) as alternate:
                        result.outcome.detail = None
                        result.outcome.retryable = None
                        result.endpoint = AIP
                        result.truncated = alias_truncated
                        result = await alternate._query(
                            result, where, center, epoch, radius, expected_ids
                        )
                    result.warnings += (f"ESA fallback to AIP: {primary_detail}",)
                    return result
                if not records:
                    result.truncated = alias_truncated
                    return result
                warnings.append(result.outcome.detail or "Continuation failed")
                result.truncated = True
                break
            previous = cursor
            for row in rows:
                try:
                    sid = _source_id(row.values["source_id"] or "")
                except ValueError as exc:
                    warnings.append(str(exc))
                    continue
                if sid <= previous and sid not in seen:
                    warnings.append("Gaia returned an out-of-order continuation row")
                if sid in seen or sid <= previous:
                    continue
                seen.add(sid)
                cursor = max(cursor, sid)
                records.append((row, result.evidence[-1]))
            if not result.truncated or not center or len(records) >= self.limit:
                break
            if cursor == previous:
                warnings.append("Gaia continuation did not advance")
                break
        result.truncated |= alias_truncated
        for i, (row, evidence) in enumerate(records, 1):
            try:
                item = _item(
                    row.values, evidence, center, epoch, reported_units=row.units
                )
                if (
                    expected_ids is not None
                    and int(item.aliases[0]) not in expected_ids
                ):
                    raise ValueError("unexpected source identifier")
                if (
                    item.separation_arcsec is None
                    or item.separation_arcsec <= radius * 3600
                ):
                    result.items.append(item)
            except ValueError as exc:
                warnings.append(f"Row {i}: {exc}")
        result.warnings = tuple(warnings)
        result.outcome.status = (
            "partial"
            if result.truncated or warnings
            else ("ok" if result.items else "empty")
        )
        return result
