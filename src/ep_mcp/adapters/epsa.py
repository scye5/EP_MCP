"""Bounded, anonymous ObsCore metadata search using astroquery's EPSA client."""

import asyncio
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from urllib.parse import urlsplit

from astropy.table import Table  # type: ignore[import-untyped]
from numpy.ma import is_masked

from ep_mcp.models import Provenance
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.ep_coverage import Instrument
from ep_mcp.models.epsa import EPSALookup, EPSAProduct
from ep_mcp.services.coordinates import transform

ENDPOINT = "https://emds.esac.esa.int/service/tap"
TABLE = "einsteinprobe.obscore_extended"
COLUMNS = tuple(EPSAProduct.model_fields)
MAX_OFFSET = 100
ROW_LIMIT = 100


class EPSAHTTPError(Exception):
    def __init__(self, status: int):
        self.status = status
        super().__init__(f"ESA EPSA returned HTTP {status}.")


def _tap(adql: str, maxrec: int, timeout: float) -> tuple[Table, bool]:
    from astroquery.esa.emds.einsteinprobe import EinsteinProbeClass  # type: ignore[import-untyped]
    from pyvo.dal import DALServiceError  # type: ignore[import-untyped]
    from requests import Response, Session

    class AnonymousSession(Session):
        def request(self, *args: Any, **kwargs: Any) -> Response:
            kwargs["timeout"] = timeout
            kwargs["allow_redirects"] = False
            return super().request(*args, **kwargs)

    with AnonymousSession() as session:
        session.trust_env = False
        client = EinsteinProbeClass(auth_session=session)
        client.TAP_URL = ENDPOINT
        try:
            result = client.tap.search(adql, maxrec=maxrec)
        except DALServiceError as exc:
            if isinstance(exc.code, int) and 400 <= exc.code <= 599:
                raise EPSAHTTPError(exc.code) from None
            raise
        return result.to_table(), result.status[0].upper() == "OVERFLOW"


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _scalar(value: Any) -> Any:
    if is_masked(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    if isinstance(value, float) and math.isnan(value):
        return None
    return value.strip() or None if isinstance(value, str) else value


def _reference(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid EPSA URL")
    parsed = urlsplit(value)
    if parsed.scheme == "https" and parsed.netloc == "emds.esac.esa.int":
        return value
    return None


class EPSAProvider:
    """One TAP query per search, with a bounded number of in-flight workers."""

    def __init__(
        self,
        timeout: float,
        concurrency: int,
        *,
        tap: Callable[[str, int, float], tuple[Table, bool]] = _tap,
        synthetic: bool = False,
    ):
        self.timeout = timeout
        self._slots = asyncio.Semaphore(concurrency)
        self._tap = tap
        self.synthetic = synthetic

    async def search(
        self,
        *,
        obs_id: str | None = None,
        target_name: str | None = None,
        position: EquatorialPosition | None = None,
        radius_arcsec: float = 60,
        instrument: Instrument | None = None,
        product_type: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> EPSALookup:
        if sum(value is not None for value in (obs_id, target_name, position)) != 1:
            return EPSALookup(
                status="invalid_input", detail="Supply one EPSA search target."
            )
        if not 0 <= offset <= MAX_OFFSET or not 1 <= limit <= ROW_LIMIT:
            return EPSALookup(
                status="invalid_input",
                detail="EPSA offset and limit must be at most 100.",
            )
        if obs_id is not None:
            if not re.fullmatch(r"[0-9]{1,32}", obs_id):
                return EPSALookup(
                    status="invalid_input", detail="Supply a numeric EP ObsID."
                )
            where = f"obs_id = {_literal(obs_id)}"
        elif target_name is not None:
            target_name = target_name.strip()
            if not target_name or any(
                ord(c) < 32 or ord(c) == 127 for c in target_name
            ):
                return EPSALookup(
                    status="invalid_input",
                    detail="Supply a printable EPSA target name.",
                )
            where = f"UPPER(target_name) = {_literal(target_name.upper())}"
        else:
            assert position is not None
            center = transform(position, "ICRS")
            where = (
                "1=CONTAINS(POINT('ICRS',s_ra,s_dec),"
                f"CIRCLE('ICRS',{center.ra_deg},{center.dec_deg},{radius_arcsec / 3600}))"
            )
        if instrument is not None:
            where += f" AND instrument_name = {_literal(instrument)}"
        if product_type is not None:
            where += f" AND dataproduct_type = {_literal(product_type)}"

        maxrec = offset + limit + 1
        adql = (
            f"SELECT TOP {maxrec} {', '.join(COLUMNS)} FROM {TABLE} WHERE {where} "
            "ORDER BY obs_id, filename"
        )
        digest = sha256(adql.encode()).hexdigest()
        lookup = EPSALookup(
            status="unavailable",
            synthetic=self.synthetic,
            provenance=Provenance(
                evidence_id=f"epsa:{digest}",
                provider="ESA Einstein Probe Space Archive",
                record_id=obs_id or target_name or "sky cone",
                source_url=f"{ENDPOINT}/sync",
                retrieved_at=datetime.now(UTC),
                field_locator=TABLE,
                extraction_method="astroquery EinsteinProbe TAP ADQL (public ObsCore metadata)",
                request_sha256=digest,
            ),
        )
        try:
            async with asyncio.timeout(self.timeout):
                await self._slots.acquire()
                worker = asyncio.create_task(
                    asyncio.to_thread(self._tap, adql, maxrec, self.timeout)
                )
                # A timed-out request can still have a synchronous HTTP worker.
                worker.add_done_callback(self._release_slot)
                table, overflow = await asyncio.shield(worker)
        except TimeoutError:
            lookup.detail = "ESA EPSA metadata request timed out."
            return lookup
        except EPSAHTTPError as exc:
            lookup.detail = str(exc)
            return lookup
        except Exception:
            lookup.detail = "ESA EPSA metadata request failed."
            return lookup

        try:
            if not set(COLUMNS).issubset(table.colnames):
                raise ValueError("Missing ObsCore columns")
            units = {
                name: str(table[name].unit)
                for name in COLUMNS
                if table[name].unit is not None
            }
            items = []
            for row in table[offset : offset + limit]:
                values = {name: _scalar(row[name]) for name in COLUMNS}
                values["access_url"] = _reference(values["access_url"])
                item = EPSAProduct.model_validate(values, strict=True)
                if obs_id is not None and item.obs_id != obs_id:
                    raise ValueError("Unexpected observation ID")
                if (
                    target_name is not None
                    and (item.target_name or "").upper() != target_name.upper()
                ):
                    raise ValueError("Unexpected target name")
                if instrument is not None and item.instrument_name != instrument:
                    raise ValueError("Unexpected instrument")
                if product_type is not None and item.dataproduct_type != product_type:
                    raise ValueError("Unexpected product type")
                items.append(item)
        except (TypeError, ValueError):
            lookup.detail = "ESA EPSA returned invalid ObsCore metadata."
            return lookup

        truncated = overflow or len(table) > offset + limit
        next_offset = offset + len(items)
        lookup.items = items
        lookup.units = units
        lookup.truncated = truncated
        lookup.status = "partial" if truncated else "ok" if items else "empty"
        if truncated and items and next_offset <= MAX_OFFSET:
            lookup.next_offset = next_offset
        return lookup

    def _release_slot(self, worker: asyncio.Task[tuple[Table, bool]]) -> None:
        self._slots.release()
        if not worker.cancelled():
            worker.exception()
