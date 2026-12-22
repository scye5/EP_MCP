"""Dedicated adapter for the observed ESA HiLIGT browser JSON protocol."""

import asyncio
import json
import math
from datetime import datetime, timedelta
from pydantic import JsonValue

import httpx
from ep_survey_contract.hiligt import (
    HILIGT,
    measurement_kind,
    number as _number,
    request_parameters,
)

from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.xray_surveys import FLUX, Result, _History
from ep_mcp.models import EnergyBand, Epoch, Provenance
from ep_mcp.models.archive import (
    EquatorialPosition,
    NativeQuantity,
    ProviderCapabilities,
    TimeWindow,
    XRayMeasurement,
)
from ep_mcp.services.coordinates import transform


def _text(value: object) -> str | None:
    if value is None or str(value).strip().lower() in ("", "null"):
        return None
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise ValueError("invalid scalar")
    return str(value).strip()


def _epoch(value: object) -> Epoch | None:
    raw = _text(value)
    if raw is None:
        return None
    stamp = datetime.fromisoformat(raw)
    return Epoch(
        value=raw,
        format="ISO 8601",
        scale="UTC" if stamp.utcoffset() == timedelta(0) else None,
    )


def _validate_target(row: dict[str, JsonValue], pos: EquatorialPosition) -> None:
    for key, expected in (("_ra", pos.ra_deg), ("_dec", pos.dec_deg)):
        coord = _number(row[key])
        if coord is None or not math.isclose(coord, expected, rel_tol=0, abs_tol=1e-5):
            raise ValueError("response position differs from request")


class HiligtProvider(_History):
    """Read one configured mission. Retain the mission labels and model echoed by ESA."""

    extraction_method = "ESA HiLIGT browser JSON"
    endpoint, mission, release = HILIGT, "HiLIGT", None

    def __init__(
        self,
        archive_mission: str = "XMMpnt",
        *,
        sigma: int = 3,
        power_law_slope: float = 1.7,
        nh_cm2: float = 3e20,
        blackbody_ev: int | None = None,
        use_catalogue: bool = True,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.parameters = request_parameters(
            0,
            0,
            archive_mission,
            sigma,
            power_law_slope,
            nh_cm2,
            blackbody_ev,
            use_catalogue,
        )
        self.archive_mission = archive_mission
        self.release = "eRASS1" if archive_mission == "eROSITA" else None
        super().__init__(policy=policy, transport=transport)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider="HiLIGT",
            operations=("query_history",),
            supported_frames=("ICRS", "FK5_J2000"),
            limitations=(
                f"One mission per query: {self.archive_mission}",
                "Browser protocol; timestamp scale is not uniformly declared.",
            ),
        )

    async def query_history(
        self, position: EquatorialPosition, window: TimeWindow | None = None
    ) -> Result:
        result = self._result(position, window)
        if window is not None:
            result.outcome.detail = (
                "HiLIGT dates lack a uniformly verified time scale for window filtering"
            )
            return result
        pos = transform(position, "ICRS")
        params = {k: str(v) for k, v in self.parameters.items()}
        params.update(ra=str(pos.ra_deg), dec=str(pos.dec_deg))
        deadline = asyncio.get_running_loop().time() + self.http.policy.total_seconds
        payload = await self._fetch(result, params)
        if payload is None:
            return result
        if (
            payload.strip().startswith(b"[")
            and not payload.strip().endswith(b"]")
            and self.http.policy.retries > 0
        ):
            # ESA has returned HTTP 200 followed only by the opening array token.
            # Retry the identical query once, retaining the original response digest.
            original_evidence = result.evidence
            try:
                async with asyncio.timeout_at(deadline):
                    repeated = await self._fetch(result, params)
            except TimeoutError:
                repeated = None
            result.outcome.query["incomplete_response_retries"] = 1
            if repeated is not None:
                payload = repeated
                result.evidence = (*result.evidence, *original_evidence)
            else:
                result.evidence = original_evidence
        try:
            rows = json.loads(payload)
            if not isinstance(rows, list):
                raise ValueError("expected JSON observation array")
        except (ValueError, UnicodeError) as exc:
            if (
                isinstance(exc, json.JSONDecodeError)
                and payload.strip().startswith(b"[")
                and not payload.strip().endswith(b"]")
            ):
                result.outcome.status = "unavailable"
                result.outcome.detail = "Incomplete HiLIGT JSON observation array."
                result.outcome.retryable = True
                return result
            result.outcome.status, result.outcome.detail = (
                "unavailable",
                f"Invalid HiLIGT response: {exc}",
            )
            return result
        seen = set()
        warnings = []
        service_errors = 0
        for index, row in enumerate(rows):
            try:
                if not isinstance(row, dict) or not isinstance(row.get("_status"), str):
                    raise ValueError("missing row status")
                if row["_status"] in ("Ok", "NoDataFound"):
                    _validate_target(row, pos)
                if row["_status"] == "NoDataFound":
                    continue
                if row["_status"] != "Ok":
                    service_errors += 1
                    warnings.append(f"Mission service error in row {index}")
                    continue
                fingerprint = json.dumps(row, sort_keys=True, allow_nan=False)
                if fingerprint in seen:
                    continue
                items = self._items(row, index, result.evidence[0])
                seen.add(fingerprint)
                result.items.extend(items)
                first = items[0]
                if first.epoch is None or first.observation_id is None:
                    warnings.append(
                        f"Row {index} lacks a start date or observation identifier"
                    )
                if first.kind == "upper_limit" and first.confidence_convention is None:
                    warnings.append(
                        f"Row {index} lacks reported upper-limit significance"
                    )
            except (ValueError, KeyError, TypeError) as exc:
                warnings.append(f"Row {index}: {exc}")
        result.warnings = tuple(warnings)
        if warnings:
            result.outcome.status = (
                "unavailable" if service_errors == len(rows) else "partial"
            )
            result.outcome.detail = warnings[0]
        elif not result.items:
            result.outcome.status = "empty"
        elif all(item.kind == "upper_limit" for item in result.items):
            result.outcome.status = "nondetection"
        else:
            result.outcome.status = "ok"
        return result

    def _items(
        self,
        row: dict[str, JsonValue],
        index: int,
        evidence: Provenance,
    ) -> list[XRayMeasurement]:
        rate = _number(row["_crate"])
        limit = _number(row["_ul"])
        kind = measurement_kind(
            rate, limit, _number(row.get("_crate_flux")), _number(row.get("_ul_flux"))
        )
        is_limit = kind == "upper_limit"
        model = row.get("_model")
        if (
            not isinstance(model, list)
            or len(model) != 3
            or model[1] not in ("plaw", "bbody")
        ):
            raise ValueError("unknown returned spectral model")
        nh, parameter = _number(model[0]), _number(model[2])
        if nh is None or nh < 0 or parameter is None:
            raise ValueError("invalid spectral model parameters")
        spectrum = (
            f"power law, slope {parameter:g}"
            if model[1] == "plaw"
            else f"blackbody, kT {parameter:g} keV"
        )
        obsid = _text(row.get("_obsid"))
        mission = _text(row["_mission"])
        if not mission:
            raise ValueError("missing returned mission")
        sigma = _number(row.get("_ulsig"))
        if sigma is not None and sigma <= 0:
            raise ValueError("invalid reported significance")
        exposure = _number(row.get("_exptime"))
        if exposure is not None and exposure < 0:
            raise ValueError("negative exposure")
        low, high = _number(row["_elow"]), _number(row["_ehigh"])
        if low is None or high is None:
            raise ValueError("missing band")
        band = EnergyBand(low_kev=low, high_kev=high)
        items = []
        for quantity, key, unit in (
            ("count_rate", "_ul" if is_limit else "_crate", "ct/s"),
            ("energy_flux", "_ul_flux" if is_limit else "_crate_flux", FLUX),
        ):
            value = _number(row.get(key))
            if value is None:
                continue
            if is_limit and value < 0:
                raise ValueError("negative upper limit")
            err = None if is_limit else _number(row.get(key + "_err"))
            locator = f"[{index}].{key}"
            items.append(
                XRayMeasurement(
                    kind=kind,
                    quantity="count_rate"
                    if quantity == "count_rate"
                    else "energy_flux",
                    measurement=NativeQuantity(
                        value=value, unit=unit, error_minus=err, error_plus=err
                    ),
                    mission=mission,
                    instrument=_text(row.get("_instrum")),
                    observation_id=obsid,
                    epoch=_epoch(row.get("_start_date")),
                    end_epoch=_epoch(row.get("_end_date")),
                    band=band,
                    exposure=NativeQuantity(value=exposure, unit="s")
                    if exposure is not None
                    else None,
                    confidence_convention=f"HiLIGT reported upper-limit significance {sigma:g} sigma"
                    if is_limit and sigma is not None
                    else None,
                    spectral_model=spectrum,
                    absorption=f"NH = {nh:g} cm^-2",
                    original={
                        "archive_mission": self.archive_mission,
                        "row": dict(row),
                    },
                    provenance=[
                        evidence.model_copy(
                            update={
                                "record_id": obsid or f"row {index}",
                                "field_locator": locator,
                                "evidence_id": evidence.evidence_id + "#" + locator,
                                "extraction_method": "ESA HiLIGT browser JSON",
                            }
                        )
                    ],
                )
            )
        if not items:
            raise ValueError("no published measurement for row")
        return items
