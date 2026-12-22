"""NADC DR1 eRASS1 Main detection fallback verified against the VizieR mirror."""

import asyncio
import math
from uuid import uuid4

from pydantic import JsonValue

from ep_mcp.adapters.nadc import URL, _parse, _request, failure_reason
from ep_mcp.models import EnergyBand, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    NativeQuantity,
    XRayMeasurement,
)
from ep_mcp.services.coordinates import radius_in, transform

Result = ArchiveQueryResult[XRayMeasurement]
RELEASE = "DR1 eRASS1 main"


def _number(raw: dict[str, JsonValue], key: str) -> float:
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Invalid numerical catalogue field")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError("Invalid numerical catalogue field")
    return result


def parse_erosita(
    text: str, region: Cone, limit: int, args: dict[str, JsonValue]
) -> Result:
    """Map verified NADC cone rows to selection-band catalogue detections."""
    candidates = _parse(text, region, "eROSITA", limit, args)
    items = []
    identifiers = set()
    for candidate in candidates.items:
        raw = candidate.original
        name = candidate.name
        if (
            not name
            or not name.startswith("1eRASS J")
            or name != raw.get("IAUNAME")
            or name in identifiers
            or candidate.localization is None
            or not isinstance(raw.get("DETUID"), str)
            or not raw["DETUID"]
            or raw.get("RA") != candidate.localization.ra_deg
            or raw.get("DEC") != candidate.localization.dec_deg
        ):
            raise ValueError("Unverified eRASS1 catalogue identity")
        identifiers.add(name)
        flux = _number(raw, "ML_FLUX_1")
        if flux <= 0:
            raise ValueError("Missing positive selection-band detection flux")
        error = _number(raw, "ML_FLUX_ERR_1")
        evidence = candidate.provenance[0].model_copy(
            update={
                "release": RELEASE,
                "field_locator": f"{candidate.provenance[0].field_locator}.raw.ML_FLUX_1",
            }
        )
        items.append(
            XRayMeasurement(
                kind="detection",
                quantity="energy_flux",
                mission="eROSITA",
                instrument="eROSITA",
                position=candidate.localization,
                band=EnergyBand(low_kev=0.2, high_kev=2.3),
                measurement=NativeQuantity(
                    value=flux,
                    unit="erg cm^-2 s^-1",
                    error_minus=error,
                    error_plus=error,
                ),
                confidence_convention="1-sigma combined flux error",
                detection_likelihood=_number(raw, "DET_LIKE_0"),
                original={
                    "source": name,
                    "row": raw,
                    "separation_arcsec": candidate.separation_arcsec,
                    "native_unit": "erg cm^-2 s^-1",
                    "unit_basis": "DR1 catalogue definition and independently matched VizieR MLFlux1",
                    "release_basis": "1eRASS identifier and verified DR1 Main schema; NADC does not explicitly declare release",
                },
                provenance=[evidence],
            )
        )
    candidates.outcome.release = RELEASE
    return Result(
        request_id=candidates.request_id,
        endpoint=URL,
        outcome=candidates.outcome,
        items=items,
        evidence=tuple(item.provenance[0] for item in items),
        query_limit=limit,
    )


async def nadc_erosita(region: Cone, limit: int, timeout: float) -> Result:
    """Request a complete bounded cone; unverified empty/error results remain unavailable."""
    center = transform(region.center, "ICRS")
    args: dict[str, JsonValue] = {
        "ra_deg": center.ra_deg,
        "dec_deg": center.dec_deg,
        "radius_arcsec": radius_in(region, "arcsec"),
        "catalogs": ["erosita"],
    }
    try:
        async with asyncio.timeout(timeout):
            if not 0 < radius_in(region, "arcsec") <= 3600:
                raise ValueError("Outside local cone limit")
            return parse_erosita(await _request(args), region, limit, args)
    except Exception as exc:
        return Result(
            request_id=str(uuid4()),
            endpoint=URL,
            outcome=ProviderOutcome(
                provider="eROSITA",
                release=RELEASE,
                operation="cone_search",
                query={"region": region.model_dump(mode="json"), "arguments": args},
                status="unavailable",
                detail=f"NADC eROSITA fallback: {failure_reason(exc)}",
            ),
            query_limit=limit,
        )
