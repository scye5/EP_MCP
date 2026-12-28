"""Read processed eRODat SCS and HEASARC TAP/SIA catalogue results."""

import io
import math
import struct
from xml.etree import ElementTree as ET

import httpx

from astropy.io.votable import parse_single_table  # type: ignore[import-untyped]
from ep_survey_contract import ERODAT, SurveyServiceError

from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.xray_surveys import Result, _BoundedCatalogue, _History
from ep_mcp.models import EnergyBand, Localization
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    EquatorialPosition,
    NativeQuantity,
    ObservationCoverage,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
)
from ep_mcp.services.coordinates import radius_in, separation_arcsec, transform

Row = dict[str, str | None]
FLUX_UNITS = {"cm**-2.erg.s**-1", "erg.s**-1.cm**-2"}
CATALOGUES = {
    "DR1_Main": ((0.2, 2.3),),
    "DR2_Main": ((0.2, 2.3),),
    "DR1_Hard": ((0.2, 0.6), (0.6, 2.3), (2.3, 5.0)),
    "DR2_Hard": ((0.2, 0.6), (0.6, 2.3), (2.3, 5.0)),
}


def _table(
    data: bytes, table_id: str | None = None
) -> tuple[dict[str, str], list[Row], bool]:
    """Accept inline TABLEDATA or HEASARC inline base64 BINARY only."""
    root = ET.fromstring(data)
    statuses = [
        i.get("value") for i in root.findall(".//{*}INFO[@name='QUERY_STATUS']")
    ]
    if "ERROR" in statuses or any(
        i.get("name", "").lower() == "error" for i in root.iter()
    ):
        raise SurveyServiceError("archive reported a service error")
    tables = root.findall(".//{*}TABLE")
    if len(tables) != 1 or tables[0].get("ID") != table_id:
        raise ValueError("unexpected result table")
    if table_id is None and (not statuses or set(statuses) - {"OK", "OVERFLOW"}):
        raise ValueError("missing or unknown query status")
    if table_id and root.find(".//{*}COOSYS[@system='ICRS']") is None:
        raise ValueError("missing catalogue coordinate system")
    table = tables[0]
    fields = table.findall("{*}FIELD")
    units = {f.get("name", ""): f.get("unit", "") for f in fields}
    if not units or len(units) != len(fields) or "" in units:
        raise ValueError("invalid column definitions")
    body = table.find("{*}DATA/{*}TABLEDATA")
    rows = []
    if body is not None:
        for tr in body.findall("{*}TR"):
            rows.append(
                dict(
                    zip(
                        units,
                        [(c.text or "").strip() or None for c in tr.findall("{*}TD")],
                        strict=True,
                    )
                )
            )
    else:
        stream = table.find("{*}DATA/{*}BINARY/{*}STREAM")
        if (
            stream is None
            or stream.get("encoding") != "base64"
            or any(k.endswith("href") for e in root.iter() for k in e.attrib)
        ):
            raise ValueError("expected inline VOTable rows")
        # Parse the validated inline table in isolation from external resources.
        try:
            decoded = parse_single_table(io.BytesIO(data)).array
        except (IndexError, EOFError, struct.error) as exc:
            raise ValueError("truncated inline BINARY data") from exc
        for record in decoded:
            rows.append(
                {
                    key: None if record.mask[key] else str(record[key]).strip() or None
                    for key in units
                }
            )
    return units, rows, "OVERFLOW" in statuses


def _number(row: Row, key: str) -> float | None:
    value = row[key]
    if value is None or value.lower() == "nan":
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"invalid {key}")
    return result


def _schema(units: dict[str, str], expected: dict[str, str]) -> None:
    for key, unit in expected.items():
        if units.get(key) != unit:
            raise ValueError(f"missing {key} or unexpected units")


def _location(row: Row) -> tuple[EquatorialPosition, Localization]:
    p = EquatorialPosition(
        ra_deg=float(row["ra"] or ""), dec_deg=float(row["dec"] or ""), frame="ICRS"
    )
    return p, Localization(
        ra_deg=p.ra_deg, dec_deg=p.dec_deg, original=p.model_dump(mode="json")
    )


class ErositaCatalogueProvider(_BoundedCatalogue):
    """Mission-native SCS, with one selected release and selection band."""

    release: str
    mission, endpoint = "eROSITA", ERODAT + "catalogue/SCS"

    def __init__(
        self,
        catalogue: str = "DR1_Main",
        *,
        radius_arcsec: float = 90,
        limit: int = 100,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if catalogue not in CATALOGUES:
            raise ValueError("unknown eRODat catalogue")
        self.release = catalogue
        super().__init__(
            radius_arcsec=radius_arcsec, limit=limit, policy=policy, transport=transport
        )

    def capabilities(self) -> ProviderCapabilities:
        return (
            super()
            .capabilities()
            .model_copy(update={"operations": ("query_history", "cone_search")})
        )

    async def cone_search(self, region: Cone) -> Result:
        result = self._result(region.center, None)
        result.outcome.operation = "cone_search"
        result.outcome.query["region"] = region.model_dump(mode="json")
        return await self._search(result, region.center, radius_in(region, "deg"))

    async def query_history(
        self, position: EquatorialPosition, window: TimeWindow | None = None
    ) -> Result:
        result = self._result(position, window)
        if window is not None:
            return result
        return await self._search(result, position, self.radius / 3600)

    async def _search(
        self, result: Result, position: EquatorialPosition, radius: float
    ) -> Result:
        if not 0 < radius <= 1:
            result.outcome.status, result.outcome.detail = (
                "invalid_input",
                "local cone limit is one degree",
            )
            return result
        center = transform(position, "ICRS")
        data = await self._fetch(
            result,
            dict(
                CAT=self.release,
                RA=str(center.ra_deg),
                DEC=str(center.dec_deg),
                SR=str(radius),
                VERB="3",
            ),
        )
        if data is None:
            return result
        try:
            units, rows, overflow = _table(data, self.release)
            bands = CATALOGUES[self.release]
            _schema(
                units,
                {
                    "ra": "deg",
                    "dec": "deg",
                    "iauname": "",
                    "detuid": "",
                    "det_like_0": "",
                },
            )
            i = len(bands)  # Main band 1 and Hard band 3 select catalogue detections.
            low, high = bands[-1]
            if units.get(f"ml_flux_{i}") not in FLUX_UNITS:
                raise ValueError("unexpected flux unit")
            _schema(units, {f"ml_exp_{i}": "s"})
            for prefix in ("ml_flux_err_", "ml_flux_lowerr_", "ml_flux_uperr_"):
                if prefix + str(i) not in units:
                    raise ValueError("missing flux error column")
            result.truncated = overflow or len(rows) > self.limit
            warnings = set()
            for row in rows[: self.limit]:
                pos, loc = _location(row)
                ident = row["detuid"]
                if not ident or not row["iauname"]:
                    raise ValueError("missing detection ID or name")
                field = f"ml_flux_{i}"
                value = _number(row, field)
                if value is None:
                    warnings.add("Missing catalogue band flux")
                    continue
                errors = []
                for prefix in ("ml_flux_lowerr_", "ml_flux_uperr_"):
                    key = prefix + str(i)
                    errors.append(
                        _number(row, key) if units[key] in FLUX_UNITS else None
                    )
                if any(
                    units[p + str(i)] not in FLUX_UNITS
                    for p in ("ml_flux_err_", "ml_flux_lowerr_", "ml_flux_uperr_")
                ):
                    warnings.add(
                        "Flux error has incompatible native units; see original row and units"
                    )
                exposure = _number(row, f"ml_exp_{i}")
                likelihood = f"det_like_{i}" if len(bands) > 1 else "det_like_0"
                result.items.append(
                    XRayMeasurement(
                        kind="detection",
                        quantity="energy_flux",
                        mission=self.mission,
                        instrument="eROSITA",
                        detection_likelihood=_number(row, likelihood),
                        position=loc,
                        band=EnergyBand(low_kev=low, high_kev=high),
                        measurement=NativeQuantity(
                            value=value,
                            unit=units[field],
                            error_minus=errors[0],
                            error_plus=errors[1],
                        ),
                        exposure=NativeQuantity(value=exposure, unit="s")
                        if exposure is not None
                        else None,
                        confidence_convention="catalogue 1-sigma errors",
                        original={
                            "row": dict(row),
                            "units": dict(units),
                            "field": field,
                            "detection_run_bands_kev": [list(b) for b in bands],
                            "separation_arcsec": separation_arcsec(pos, center),
                        },
                        provenance=[
                            result.evidence[0].model_copy(
                                update={"record_id": ident, "field_locator": field}
                            )
                        ],
                    )
                )
            result.warnings = tuple(sorted(warnings))
            result.outcome.status = (
                "partial"
                if warnings or result.truncated
                else ("ok" if rows else "empty")
            )
        except SurveyServiceError as exc:
            result.outcome.detail = str(exc)
        except (KeyError, ValueError, ET.ParseError) as exc:
            result.outcome.status, result.outcome.detail = (
                "partial",
                f"Incomplete eRODat response: {exc}",
            )
        return result


class RosatPleiadesProvider(_BoundedCatalogue):
    """Published PSPC photometry of targeted Pleiades members (Micela et al. 1996)."""

    mission, release, endpoint = (
        "ROSAT",
        "PLEIADXRAY (1996)",
        "https://heasarc.gsfc.nasa.gov/xamin/vo/tap/sync",
    )

    async def query_history(
        self, position: EquatorialPosition, window: TimeWindow | None = None
    ) -> Result:
        result = self._result(position, window)
        if window is not None:
            return result
        p = transform(position, "ICRS")
        query = (
            f"SELECT TOP {self.limit + 1} name,ra,dec,limit_count_rate,count_rate,snr FROM pleiadxray "
            f"WHERE 1=CONTAINS(POINT('ICRS',ra,dec),CIRCLE('ICRS',{p.ra_deg},{p.dec_deg},{self.radius / 3600}))"
        )
        data = await self._fetch(
            result,
            dict(
                REQUEST="doQuery",
                LANG="ADQL",
                FORMAT="votable",
                MAXREC=str(self.limit + 1),
                QUERY=query,
            ),
        )
        if data is None:
            return result
        try:
            units, rows, overflow = _table(data)
            _schema(
                units,
                {
                    "name": "",
                    "ra": "deg",
                    "dec": "deg",
                    "limit_count_rate": "",
                    "count_rate": "ct/s",
                    "snr": "",
                },
            )
            for row in rows[: self.limit]:
                pos, loc = _location(row)
                rate = _number(row, "count_rate")
                flag = row["limit_count_rate"]
                if flag not in (None, "<") or rate is None or not row["name"]:
                    raise ValueError("missing or invalid rate or limit qualifier")
                result.items.append(
                    XRayMeasurement(
                        kind="upper_limit" if flag else "detection",
                        quantity="count_rate",
                        mission="ROSAT",
                        instrument="PSPC",
                        position=loc,
                        signal_to_noise=_number(row, "snr"),
                        measurement=NativeQuantity(unit="ct/s", value=rate),
                        original={
                            "row": dict(row),
                            "separation_arcsec": separation_arcsec(pos, p),
                        },
                        provenance=[
                            result.evidence[0].model_copy(
                                update={
                                    "record_id": row["name"],
                                    "field_locator": "count_rate",
                                }
                            )
                        ],
                    )
                )
            result.truncated = overflow or len(rows) > self.limit
            result.outcome.status = (
                "partial"
                if result.truncated
                else "empty"
                if not rows
                else "nondetection"
                if all(i.kind == "upper_limit" for i in result.items)
                else "ok"
            )
        except SurveyServiceError as exc:
            result.outcome.detail = str(exc)
        except (KeyError, ValueError, ET.ParseError) as exc:
            result.outcome.status, result.outcome.detail = (
                "partial",
                f"Incomplete PSPC response: {exc}",
            )
        return result


class RosatCoverageProvider(_History):
    """Image/observation discovery only; nominal footprints carry no sensitivity estimate."""

    mission, release, endpoint = (
        "ROSAT",
        "ROSMASTER",
        "https://heasarc.gsfc.nasa.gov/xamin/vo/sia",
    )

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider="ROSAT",
            release=self.release,
            operations=("query_coverage",),
            supported_frames=("ICRS", "FK5_J2000"),
            max_radius_deg=1,
            limitations=(
                "SIA returns image metadata; blank footprints leave target coverage unknown.",
            ),
        )

    async def query_coverage(
        self, region: Cone
    ) -> ArchiveQueryResult[ObservationCoverage]:
        # SIA takes the width of a rectangular region in degrees.
        base = self._result(region.center, None)
        result = ArchiveQueryResult[ObservationCoverage](
            request_id=base.request_id, outcome=base.outcome, endpoint=self.endpoint
        )
        result.outcome.operation = "query_coverage"
        result.outcome.query["region"] = region.model_dump(mode="json")
        r = radius_in(region, "deg")
        if r > 1:
            result.outcome.status, result.outcome.detail = (
                "invalid_input",
                "local discovery radius exceeds one degree",
            )
            return result
        p = transform(region.center, "ICRS")
        data = await self._fetch(
            result,
            dict(table="rosmaster", POS=f"{p.ra_deg},{p.dec_deg}", SIZE=str(2 * r)),
        )
        if data is None:
            return result
        try:
            units, rows, overflow = _table(data)
            _schema(
                units,
                {
                    "obs_id": "",
                    "instrument_name": "",
                    "t_exptime": "s",
                    "s_region": "deg",
                    "s_ra": "deg",
                    "s_dec": "deg",
                },
            )
            seen = set()
            for row in rows:
                obs = row["obs_id"]
                if not obs:
                    raise ValueError("missing observation ID")
                signature = (obs, row["instrument_name"], row["s_region"])
                if signature in seen:
                    continue
                seen.add(signature)
                exp = _number(row, "t_exptime")
                result.items.append(
                    ObservationCoverage(
                        observation_id=obs,
                        instrument=row["instrument_name"],
                        footprint=row["s_region"],
                        exposure=NativeQuantity(value=exp, unit="s")
                        if exp is not None
                        else None,
                        original=dict(row),
                        provenance=[
                            result.evidence[0].model_copy(
                                update={"record_id": obs, "field_locator": "obs_id"}
                            )
                        ],
                    )
                )
            result.truncated = overflow
            result.outcome.status = "partial" if overflow else "ok" if rows else "empty"
        except SurveyServiceError as exc:
            result.outcome.detail = str(exc)
        except (KeyError, ValueError, ET.ParseError) as exc:
            result.outcome.status, result.outcome.detail = (
                "partial",
                f"Incomplete coverage response: {exc}",
            )
        return result


class RosatHeasarcProvider(_BoundedCatalogue):
    """Independent HEASARC 2RXS count-rate catalogue access."""

    mission, release = "ROSAT", "2RXS"
    endpoint = "https://heasarc.gsfc.nasa.gov/xamin/vo/tap/sync"

    async def cone_search(self, region: Cone) -> Result:
        result = self._result(region.center, None)
        result.outcome.operation = "cone_search"
        point = transform(region.center, "ICRS")
        radius = radius_in(region, "deg")
        if not 0 < radius <= 1:
            result.outcome.status = "invalid_input"
            return result
        query = (
            f"SELECT TOP {self.limit + 1} name,ra,dec,count_rate,count_rate_error "
            "FROM rass2rxs WHERE 1=CONTAINS(POINT('ICRS',ra,dec),"
            f"CIRCLE('ICRS',{point.ra_deg},{point.dec_deg},{radius})) ORDER BY name"
        )
        raw = await self._fetch(result, dict(
            REQUEST="doQuery", LANG="ADQL", FORMAT="votable",
            MAXREC=str(self.limit + 1), QUERY=query,
        ))
        if raw is None:
            return result
        try:
            units, rows, overflow = _table(raw)
            _schema(units, dict(name="", ra="deg", dec="deg", count_rate="ct/s",
                                count_rate_error="ct/s"))
            detections = []
            for row in rows[:self.limit]:
                pos, location = _location(row)
                distance = separation_arcsec(point, pos)
                name, rate = row["name"], _number(row, "count_rate")
                error = _number(row, "count_rate_error")
                if not name or rate is None or distance > radius * 3600 + 1e-4:
                    raise ValueError("Invalid 2RXS measurement or position")
                detections.append(XRayMeasurement(
                    kind="detection", quantity="count_rate", mission="ROSAT", instrument="PSPC",
                    position=location, band=EnergyBand(low_kev=0.1, high_kev=2.4),
                    measurement=NativeQuantity(value=rate, unit="ct/s", error_minus=error, error_plus=error),
                    original={"row":row,"separation_arcsec":distance, "catalogue":"rass2rxs"},
                    provenance=[result.evidence[0].model_copy(
                        update={"record_id":name,"field_locator":"count_rate"})],
                ))
            result.items = detections
            result.truncated = overflow or len(rows)>self.limit
            result.outcome.status = "partial" if rows or result.truncated else "empty"
            if rows:
                result.outcome.detail = "HEASARC count rates; fitted-flux supplement unavailable."
        except (ValueError, ET.ParseError) as exc:
            result.outcome.detail = f"Invalid HEASARC 2RXS response: {exc}"
        return result
