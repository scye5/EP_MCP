"""Processed ROSAT and eROSITA catalogue measurements and eRASS1 positional limits."""

import json
import math
from datetime import UTC, datetime
from hashlib import sha256
from typing import Self, TypeVar
from urllib.parse import urlencode
from uuid import uuid4
from xml.etree.ElementTree import ParseError

import httpx
from ep_survey_contract import (
    CATALOGS,
    DR1_BANDS,
    ERODAT,
    VIZIER,
    SurveyServiceError,
    catalogue_params,
    survey_rows,
)

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import EnergyBand, Localization, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    ArchiveRecord,
    EquatorialPosition,
    NativeQuantity,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
)
from ep_mcp.services.coordinates import radius_in, transform

RecordT = TypeVar("RecordT", bound=ArchiveRecord)
Result = ArchiveQueryResult[XRayMeasurement]
FLUX = "erg cm^-2 s^-1"
NATIVE = ERODAT + "upperlimit/service"


class _History:
    """One bounded archive endpoint and release per provider instance."""

    extraction_method = "published survey service"
    endpoint: str
    mission: str
    release: str | None

    def __init__(
        self,
        *,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        base, self.path = self.endpoint.rsplit("/", 1)
        self.http = ArchiveHTTP(base + "/", policy or HttpPolicy(), transport=transport)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.http.__aexit__(*args)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=self.mission,
            release=self.release,
            operations=("query_history",),
            supported_frames=("ICRS", "FK5_J2000"),
            limitations=("Survey products have no observation-level time filter.",),
        )

    def _result(
        self, position: EquatorialPosition, window: TimeWindow | None
    ) -> Result:
        result = Result(
            request_id=str(uuid4()),
            endpoint=self.endpoint,
            query_limit=self.capabilities().max_rows,
            outcome=ProviderOutcome(
                provider=self.mission,
                operation="query_history",
                query={"position": position.model_dump(mode="json")},
                release=self.release,
                status="unavailable",
            ),
        )
        if window is not None:
            result.outcome.query["window"] = window.model_dump(mode="json")
            result.outcome.status = "unsupported"
            result.outcome.detail = (
                "Observation-level time filtering unavailable for this survey product"
            )
        return result

    async def _fetch(
        self, result: ArchiveQueryResult[RecordT], params: dict[str, str]
    ) -> bytes | None:
        result.outcome.query["parameters"] = dict(params)
        try:
            data = await self.http.get(self.path, params)
        except ArchiveHTTPError as exc:
            result.outcome.status = (
                "partial" if exc.kind == "oversize" else "unavailable"
            )
            result.outcome.detail = (
                f"{exc.kind} (HTTP {exc.status}, attempts={exc.attempts})"
            )
            result.outcome.retryable = exc.retryable
            return None
        url = self.endpoint + "?" + urlencode(params)
        digest = sha256(data).hexdigest()
        result.evidence = (
            Provenance(
                evidence_id="sha256:" + digest,
                provider=self.mission,
                record_id=self.release or self.path,
                source_url=url,
                release=self.release,
                retrieved_at=datetime.now(UTC),
                field_locator="response",
                extraction_method=self.extraction_method,
                request_sha256=sha256(url.encode()).hexdigest(),
                response_sha256=digest,
            ),
        )
        return data


class _BoundedCatalogue(_History):
    """Shared angular and row budgets for source catalogues."""

    def __init__(
        self,
        *,
        radius_arcsec: float = 90,
        limit: int = 100,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if (
            not 0 < radius_arcsec <= 3600
            or type(limit) is not int
            or not 1 <= limit <= 1000
        ):
            raise ValueError(
                "Expected radius (0,3600] arcsec and 1–1000 catalogue rows"
            )
        self.radius, self.limit = radius_arcsec, limit
        super().__init__(policy=policy, transport=transport)

    def capabilities(self) -> ProviderCapabilities:
        return (
            super()
            .capabilities()
            .model_copy(update={"max_rows": self.limit, "max_radius_deg": 1.0})
        )


class _Catalogue(_BoundedCatalogue):
    endpoint = VIZIER
    survey: str

    async def query_history(
        self, position: EquatorialPosition, window: TimeWindow | None = None
    ) -> Result:
        result = self._result(position, window)
        if window is not None:
            return result
        return await self._search(result, position, self.radius)

    async def _search(
        self, result: Result, position: EquatorialPosition, radius_arcsec: float
    ) -> Result:
        center = transform(position, "FK5_J2000")
        params = catalogue_params(
            self.survey, center.ra_deg, center.dec_deg, radius_arcsec, self.limit
        )
        data = await self._fetch(
            result, {key: str(value) for key, value in params.items()}
        )
        if data is None:
            return result
        try:
            rows, overflow = survey_rows(data, self.survey)
            rows.sort(key=lambda r: float(r["_r"] or 0))
            result.truncated = overflow or len(rows) > self.limit
            warnings = []
            for index, row in enumerate(rows[: self.limit], 1):
                try:
                    items = self._measurements(row, result.evidence[0])
                    if not items:
                        warnings.append(f"Row {index} lacks a published measurement")
                    result.items.extend(items)
                except ValueError as exc:
                    warnings.append(f"Invalid row {index}: {exc}")
            result.warnings = tuple(warnings)
            result.outcome.status = (
                "partial"
                if result.truncated or warnings
                else ("ok" if rows else "empty")
            )
        except SurveyServiceError as exc:
            result.outcome.detail = str(exc)
        except (ValueError, ParseError) as exc:
            result.outcome.status, result.outcome.detail = (
                "partial",
                f"Incomplete catalogue response: {exc}",
            )
        return result

    def _measurements(
        self, row: dict[str, str | None], evidence: Provenance
    ) -> list[XRayMeasurement]:
        table, cols = CATALOGS[self.survey]
        source = row[cols[0]]
        rosat = self.survey != "erosita"
        pointed = self.survey == "pointed"
        pos = EquatorialPosition(
            ra_deg=float(row[cols[1]] or ""),
            dec_deg=float(row[cols[2]] or ""),
            frame="FK5_J2000" if rosat else "ICRS",
        )
        icrs = transform(pos, "ICRS")
        loc = Localization(
            ra_deg=icrs.ra_deg,
            dec_deg=icrs.dec_deg,
            original=pos.model_dump(mode="json"),
        )
        fields = (
            [("CRate", "e_CRate"), ("Fluxp", None)]
            if rosat
            else [("MLFlux1", "s_MLFlux1")]
        )
        if pointed:
            fields = [("Crate", "e_Crate")]
        likelihood = row.get(
            {"pointed": "LhMdet", "rosat": "ExiML", "erosita": "DetLike0"}[self.survey]
        )
        items = []
        for field, error in fields:
            value = row[field]
            if value is None:
                continue
            raw_error = row[error] if error else None
            err = float(raw_error) if raw_error is not None else None
            items.append(
                XRayMeasurement(
                    kind="detection",
                    mission=self.mission,
                    position=loc,
                    instrument="PSPC" if rosat else "eROSITA",
                    observation_id=row.get("ObsID"),
                    exposure=NativeQuantity(value=float(row["ExpTime"] or ""), unit="s")
                    if row.get("ExpTime") is not None
                    else None,
                    detection_likelihood=float(likelihood)
                    if likelihood is not None
                    else None,
                    quantity="count_rate"
                    if field.lower() == "crate"
                    else "energy_flux",
                    measurement=NativeQuantity(
                        value=float(value),
                        unit="ct/s" if field.lower() == "crate" else FLUX,
                        error_minus=err,
                        error_plus=err,
                    ),
                    band=EnergyBand(
                        low_kev=0.1 if rosat else 0.2, high_kev=2.4 if rosat else 2.3
                    ),
                    confidence_convention="1-sigma combined flux error"
                    if not rosat and err is not None
                    else None,
                    # EXSAS POWL stores the signed exponent of E.
                    photon_index=-float(gamma)
                    if field == "Fluxp" and (gamma := row.get("Gammap"))
                    else None,
                    spectral_model="power law" if field == "Fluxp" else None,
                    absorption="absorption corrected" if field == "Fluxp" else None,
                    original={
                        "catalogue": table,
                        "source": source,
                        "row": dict(row),
                        "separation_arcsec": float(row["_r"] or ""),
                        "native_unit": "ct/s"
                        if field.lower() == "crate"
                        else "mW.m**-2",
                    },
                    provenance=[
                        evidence.model_copy(
                            update={"record_id": source, "field_locator": field}
                        )
                    ],
                )
            )
        return items


class RosatProvider(_Catalogue):
    """ROSAT 2RXS survey catalogue."""

    survey, mission, release = "rosat", "ROSAT", "2RXS"

    def capabilities(self) -> ProviderCapabilities:
        return super().capabilities().model_copy(
            update={"operations": ("query_history", "cone_search")}
        )

    async def cone_search(self, region: Cone) -> Result:
        result = self._result(region.center, None)
        result.outcome.operation = "cone_search"
        result.outcome.query["region"] = region.model_dump(mode="json")
        radius = radius_in(region, "arcsec")
        if not 0 < radius <= 3600:
            result.outcome.status = "invalid_input"
            result.outcome.detail = "local cone limit is one degree"
            return result
        return await self._search(result, region.center, radius)


class RosatPointedProvider(_Catalogue):
    """Second pointed PSPC catalogue, VizieR IX/30/2rxp."""

    survey, mission, release = "pointed", "ROSAT", "2RXP"


class ErositaProvider(_Catalogue):
    """eROSITA-DE DR1 eRASS1 main catalogue."""

    survey, mission, release = "erosita", "eROSITA", "DR1 eRASS1 main"


class ErositaLimitProvider(_History):
    """eRODat DR1 positional bounds for one selected energy band."""

    mission, release, endpoint = "eROSITA", "DR1_eRASS1", NATIVE

    def __init__(
        self,
        *,
        band: str = "024",
        release: str = "DR1_eRASS1",
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        allowed = {"DR1_eRASS1": tuple(DR1_BANDS), "DR2_eRASSc3": ("023", "024")}
        if band not in allowed.get(release, ()):
            raise ValueError("Unknown upper-limit release or band")
        self.release = release
        self.band = band
        super().__init__(policy=policy, transport=transport)

    async def query_history(
        self, position: EquatorialPosition, window: TimeWindow | None = None
    ) -> Result:
        result = self._result(position, window)
        if window is not None:
            return result
        center = transform(position, "ICRS")
        params = dict(
            ra=str(center.ra_deg),
            dec=str(center.dec_deg),
            band=self.band,
            dr_survey=self.release,
        )
        data = await self._fetch(result, params)
        if data is None:
            return result
        try:
            row = json.loads(data)
            if not isinstance(row, dict):
                raise ValueError("expected positional result")
            if row == {"error": "Position not in DE sky"}:
                result.outcome.status, result.outcome.coverage = (
                    "empty",
                    "outside_release",
                )
                result.outcome.detail = row["error"]
                return result
            if row.get("error") not in (None, "None"):
                result.outcome.detail = "eRODat service error"
                return result
            if (
                row["band"] != self.band
                or row["dr_survey"] != self.release
                or any(
                    not math.isclose(
                        float(row[k]), float(params[k]), rel_tol=0, abs_tol=1e-8
                    )
                    for k in ("ra", "dec")
                )
                or type(row["de_sky"]) is not bool
            ):
                raise ValueError("position, footprint or release mismatch")
            if not row["de_sky"]:
                result.outcome.status, result.outcome.coverage = (
                    "empty",
                    "outside_release",
                )
                return result
            exposure = _nonnegative(row["Exposure"])
            if exposure == 0:
                result.outcome.status, result.outcome.coverage = "empty", "no_coverage"
                return result
            flag = row["Flag_pos"]
            if type(flag) is not int or flag not in (0, 1):
                raise ValueError("unknown positional flag")
            low, high = DR1_BANDS[self.band]
            for field in ("UL_B", "UL_S"):
                result.items.append(
                    XRayMeasurement(
                        kind="upper_limit",
                        quantity="energy_flux",
                        mission=self.mission,
                        instrument="eROSITA",
                        measurement=NativeQuantity(
                            value=_nonnegative(row[field]), unit=FLUX
                        ),
                        position=Localization(
                            ra_deg=center.ra_deg,
                            dec_deg=center.dec_deg,
                            original=center.model_dump(mode="json"),
                        ),
                        exposure=NativeQuantity(value=exposure, unit="s"),
                        band=EnergyBand(low_kev=low, high_kev=high),
                        confidence=0.9987,
                        confidence_convention="one-sided 3 sigma",
                        spectral_model="absorbed power law, photon index 2",
                        absorption="NH = 3e20 cm^-2",
                        statistic="smooth background"
                        if field == "UL_B"
                        else "source-map background; hypothetical additional source",
                        quality_flags=("near detected source",) if flag else (),
                        original=dict(row),
                        provenance=[
                            result.evidence[0].model_copy(
                                update={"field_locator": field}
                            )
                        ],
                    )
                )
            result.outcome.status, result.outcome.coverage = "ok", "covered"
        except (ValueError, TypeError, KeyError) as exc:
            result.outcome.status, result.outcome.detail = (
                "partial",
                f"Incomplete eRODat response: {exc}",
            )
        return result


def _nonnegative(value: object) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("expected a finite nonnegative measurement")
    return float(value)
