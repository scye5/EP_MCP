"""Read-only NED DBR overview and cone searches with native field-level evidence."""

from datetime import UTC, datetime
from hashlib import sha256
from typing import Self
from urllib.parse import urlencode
from uuid import uuid4
from xml.etree import ElementTree as ET

import httpx
from pydantic import JsonValue

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Localization, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    EquatorialPosition,
    ProviderCapabilities,
)
from ep_mcp.services.coordinates import radius_in, separation_arcsec, transform

BASE = "https://ned.ipac.caltech.edu/NED::API/"
OVERVIEW = "OverviewOfObject"
CONE = "ConeSearchByPosition"
Result = ArchiveQueryResult[Counterpart]


class NedServiceError(Exception):
    """NED explicitly reported an unsuccessful operation."""


def _table(data: bytes, named: bool) -> tuple[list[str], list[ET.Element], int]:
    root = ET.fromstring(data)
    resource = root.find("{*}RESOURCE[@type='results']")
    if root.tag.split("}")[-1] != "VOTABLE" or resource is None:
        raise ValueError("missing VOTable results resource")
    status = resource.find(".//{*}PARAM[@name='QUERY_STATUS']")
    if status is not None and status.get("value") == "ERROR":
        raise NedServiceError(
            (status.findtext("{*}DESCRIPTION") or "NED query error").strip()[:500]
        )
    if status is None or status.get("value") != "OK":
        raise ValueError("missing successful query status")
    table = resource.find("{*}TABLE")
    if table is None or table.get("name") != (OVERVIEW if named else "ConeSearch"):
        raise ValueError("unexpected result table")
    fields = table.findall("{*}FIELD")
    ids = [f.get("ID", "") for f in fields]
    units = {key: f.get("unit") for key, f in zip(ids, fields)}
    coords = ("equ_j2000_lon", "equ_j2000_lat") if named else ("ra", "dec")
    required = {"z", "ptype", *coords}
    required.update(
        {
            "CrossID_list",
            "unc_z",
            "z_refcode",
            "pos_refcode",
            "o_class_activity",
            "activity_refcode",
            "o_class_morph",
            "morph_refcode",
            "o_class_other",
        }
        if named
        else {"prefname", "sep", "zflag"}
    )
    if not required.issubset(ids) or "" in ids or len(set(ids)) != len(ids):
        raise ValueError("missing or duplicate field IDs")
    if any(units[k] != "deg" for k in coords) or (
        not named and units["sep"] != "arcmin"
    ):
        raise ValueError("unexpected coordinate or separation units")
    if units["z"] not in (None, "", "1"):
        raise ValueError("unexpected redshift unit")
    body = table.find("{*}DATA/{*}TABLEDATA")
    if body is None:
        raise ValueError("missing TABLEDATA")
    rows = body.findall("{*}TR")
    counts = {
        p.get("name"): p.get("value", "")
        for p in table.findall("{*}GROUP[@name='RESPONSE']/{*}PARAM")
    }
    available = int(counts.get("RECORDS_AVAILABLE", ""))
    if (
        int(table.get("nrows", "")) != len(rows)
        or int(counts.get("RECORDS_RETURNED", "")) != len(rows)
        or available < len(rows)
        or (named and available > 1)
    ):
        raise ValueError("inconsistent NED row counts")
    return ids, rows, available


def _item(
    row: dict[str, str | None], region: Cone | None, evidence: Provenance
) -> Counterpart:
    named = region is None
    aliases = tuple(
        x.strip() for x in (row.get("CrossID_list") or "").split(";") if x.strip()
    )
    name = (aliases[0] if aliases else None) if named else row["prefname"]
    if not name:
        raise ValueError("missing object identifier")
    ra, dec = ("equ_j2000_lon", "equ_j2000_lat") if named else ("ra", "dec")
    native = EquatorialPosition.model_validate(
        dict(ra_deg=row[ra], dec_deg=row[dec], frame="FK5_J2000")
    )
    icrs = transform(native, "ICRS")
    sep = None
    if region is not None:
        sep = separation_arcsec(native, region.center)
        if sep > radius_in(region, "arcsec") + 1e-5:
            raise ValueError("position outside query cone")
        if row["sep"] is not None and not 0 <= float(row["sep"] or "") <= 10800:
            raise ValueError("invalid published separation")

    def fields(mapping: dict[str, str]) -> dict[str, str]:
        return {key: val for key, column in mapping.items() if (val := row.get(column))}

    return Counterpart.model_validate(
        dict(
            name=name,
            aliases=aliases,
            object_type=row["ptype"],
            original=row,
            redshift=row["z"],
            redshift_error=row.get("unc_z"),
            redshift_frame="heliocentric" if row["z"] is not None else None,
            redshift_flag=row.get("zflag"),
            localization=Localization(
                ra_deg=icrs.ra_deg,
                dec_deg=icrs.dec_deg,
                original={"ra_deg": row[ra], "dec_deg": row[dec], "frame": "FK5_J2000"},
            ),
            separation_arcsec=sep,
            classifications=fields(
                {
                    "activity": "o_class_activity",
                    "morphology": "o_class_morph",
                    "other": "o_class_other",
                }
            ),
            references=fields(
                {
                    "position": "pos_refcode",
                    "redshift": "z_refcode",
                    "activity": "activity_refcode",
                    "morphology": "morph_refcode",
                }
            ),
            provenance=[evidence.model_copy(update={"record_id": name})],
        )
    )


class NedProvider:
    """Use as an async context manager; limits are local request budgets."""

    def __init__(
        self,
        *,
        limit: int = 50,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if type(limit) is not int or not 1 <= limit <= 8000:
            raise ValueError("limit must be 1 through 8000")
        self.limit = limit
        policy = policy or HttpPolicy(max_bytes=4_000_000 if limit > 1000 else 2_000_000)
        policy = policy.model_copy(
            update={"after_response_seconds": max(1.0, policy.after_response_seconds)}
        )
        self.http = ArchiveHTTP(BASE, policy, transport=transport)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.http.__aexit__(*args)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider="NED",
            operations=("resolve_name", "cone_search"),
            supported_frames=("ICRS", "FK5_J2000"),
            max_rows=self.limit,
            max_radius_deg=1,
        )

    async def resolve_name(self, name: str) -> Result:
        if (
            not isinstance(name, str)
            or not name.strip()
            or not name.isprintable()
            or len(name) > 256
        ):
            return self._result(
                "resolve_name",
                {},
                "expected a printable object name (1–256 characters)",
            )
        return await self._query(OVERVIEW, {"TARGET": name.strip()}, None)

    async def cone_search(self, region: Cone) -> Result:
        if radius_in(region, "deg") > 1:
            return self._result(
                "cone_search",
                region.model_dump(mode="json"),
                "radius exceeds local one-degree limit",
            )
        center = (
            transform(region.center, "FK5_J2000")
            if region.center.frame != "FK5_J2000"
            else region.center
        )
        return await self._query(
            CONE,
            dict(
                LON=f"{center.ra_deg}d",
                LAT=f"{center.dec_deg}d",
                RADIUS=str(radius_in(region, "arcmin")),
                CSYS="Equatorial",
                EQUINOX="J2000",
                MAXREC=str(self.limit + 1),
            ),
            region,
        )

    @staticmethod
    def _result(
        operation: str, query: dict[str, JsonValue], invalid: str | None = None
    ) -> Result:
        return Result(
            request_id=str(uuid4()),
            outcome=ProviderOutcome(
                provider="NED",
                operation=operation,
                query=query,
                status="invalid_input" if invalid else "unavailable",
                detail=invalid,
            ),
        )

    async def _query(
        self, service: str, params: dict[str, str], region: Cone | None
    ) -> Result:
        query: dict[str, JsonValue] = {"service": service, "parameters": dict(params)}
        if region:
            query["region"] = region.model_dump(mode="json")
        result = self._result("cone_search" if region else "resolve_name", query)
        result.endpoint = BASE + service
        result.query_limit = self.limit if region else None
        outcome = result.outcome
        try:
            data = await self.http.get(service, params)
        except ArchiveHTTPError as exc:
            outcome.detail = (
                f"{exc.kind} (attempts={exc.attempts}, status={exc.status})"
            )
            outcome.retryable = exc.retryable
            if exc.kind == "oversize":
                outcome.status = "partial"
            return result
        url = BASE + service + "?" + urlencode(params)
        digest = sha256(data).hexdigest()
        evidence = Provenance(
            evidence_id="sha256:" + digest,
            provider="NED",
            record_id=service,
            field_locator="RESOURCE",
            source_url=url,
            retrieved_at=datetime.now(UTC),
            extraction_method="NED DBR VOTable TABLEDATA",
            request_sha256=sha256(url.encode()).hexdigest(),
            response_sha256=digest,
        )
        result.evidence = (evidence,)
        outcome.retryable = False
        try:
            ids, rows, available = _table(data, region is None)
        except NedServiceError as exc:
            outcome.detail = f"NED service error: {exc}"
            return result
        except (ValueError, ET.ParseError) as exc:
            outcome.status, outcome.detail = (
                "partial",
                f"Incomplete NED response: {exc}",
            )
            return result
        warnings = []
        for i, xml in enumerate(rows[: self.limit], start=1):
            try:
                cells = [td.text for td in xml.findall("{*}TD")]
                row = dict(zip(ids, cells, strict=True))
                loc = f"TABLE/DATA/TABLEDATA/TR[{i}]"
                result.items.append(
                    _item(
                        row,
                        region,
                        evidence.model_copy(
                            update={
                                "field_locator": loc,
                                "evidence_id": f"sha256:{digest}#{loc}",
                            }
                        ),
                    )
                )
            except ValueError:
                warnings.append(f"Rejected invalid NED row {i}")
        result.total_count = available
        result.truncated = available > min(self.limit, len(rows))
        result.warnings = tuple(warnings)
        outcome.status = (
            "partial" if warnings or result.truncated else ("ok" if rows else "empty")
        )
        return result
