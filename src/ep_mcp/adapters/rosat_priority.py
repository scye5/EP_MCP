"""Combine NADC count rates with independently published VizieR fluxes."""

import asyncio
from collections.abc import Awaitable, Callable
from uuid import uuid4

from ep_mcp.adapters.remote_archive import remote
from ep_mcp.adapters.nadc import failure_reason
from ep_mcp.models import EnergyBand, Provenance, ProviderOutcome
from ep_mcp.models.archive import ArchiveQueryResult, Cone, XRayMeasurement
from ep_mcp.models.remote_archive import ArchiveEvidence, ArchiveLookup
from ep_mcp.services.coordinates import radius_in

Result = ArchiveQueryResult[XRayMeasurement]
Search = Callable[[Cone], Awaitable[Result]]


def _rates(data: ArchiveEvidence) -> dict[str, XRayMeasurement]:
    rates = {}
    for i, row in enumerate(data.records):
        name = str(row["source_name"])
        if name in rates:
            raise ValueError("Duplicate 2RXS identifier")
        evidence = Provenance(
            provider="ROSAT",
            release="2RXS",
            record_id=name,
            evidence_id=f"sha256:{data.response_sha256}",
            response_sha256=data.response_sha256,
            retrieved_at=data.retrieved_at,
            source_url=data.endpoint,
            field_locator=f"data.detections[{i}]",
            extraction_method=f"NADC {data.operation}",
        )
        rates[name] = XRayMeasurement.model_validate(
            dict(
                kind="detection",
                quantity="count_rate",
                mission="ROSAT",
                instrument="PSPC",
                measurement=dict(
                    value=row["value"],
                    unit="ct/s",
                    error_minus=row["error"],
                    error_plus=row["error"],
                ),
                band=EnergyBand(low_kev=0.1, high_kev=2.4),
                exposure=dict(value=row["exposure_s"], unit="s")
                if row.get("exposure_s") is not None
                else None,
                detection_likelihood=row.get("detection_likelihood"),
                position=dict(
                    ra_deg=row["ra_deg"],
                    dec_deg=row["dec_deg"],
                    original={"frame": "ICRS", "frame_assumed": True, "unit": "deg"},
                ),
                original={"source": name, "native_unit": row["unit"], "row": row},
                provenance=[evidence],
            )
        )
    return rates


def prefer_rosat(native: Search, timeout: float) -> Search:
    """Keep energy fluxes and never count two versions of one detection."""

    async def search(region: Cone) -> Result:
        direct: Result | None
        query = ArchiveLookup(
            dataset="rosat_2rxs",
            position=region.center,
            radius_arcsec=radius_in(region, "arcsec"),
        )
        try:
            async with asyncio.timeout(min(timeout / 3, 15)):
                data = await remote(query)
                rates = _rates(data)
        except Exception as exc:
            direct = await native(region)
            direct.warnings += (f"NADC 2RXS fallback to VizieR ({failure_reason(exc)})",)
            return direct
        try:
            async with asyncio.timeout(timeout * 0.60):
                direct = await native(region)
        except Exception:
            direct = None
        if direct is None or (not direct.items and not direct.query_complete):
            return Result(
                request_id=str(uuid4()),
                endpoint=data.endpoint,
                outcome=ProviderOutcome(
                    provider="ROSAT",
                    release="2RXS",
                    operation="cone_search",
                    status="partial",
                    query={
                        "region": region.model_dump(mode="json"),
                        "tool": data.operation,
                    },
                    detail="VizieR flux supplement unavailable",
                ),
                items=list(rates.values()),
                evidence=tuple(v.provenance[0] for v in rates.values()),
            )
        originals = {
            v.provenance[0].record_id: v
            for v in direct.items
            if v.quantity == "count_rate"
        }
        if (
            len(originals) != sum(v.quantity == "count_rate" for v in direct.items)
            or rates.keys() != originals.keys()
            or any(
                rate.measurement != originals[key].measurement
                for key, rate in rates.items()
            )
        ):
            direct.warnings += (
                "NADC and VizieR 2RXS records disagree. Retained native catalogue.",
            )
            return direct
        for index, item in enumerate(direct.items):
            if item.quantity == "count_rate":
                rate = rates[item.provenance[0].record_id]
                # HEASARC does not declare a frame here. Keep the identified
                # VizieR row's FK5 J2000 -> ICRS conversion for both quantities.
                if item.position is not None:
                    rate.position = item.position.model_copy(deep=True)
                    rate.original["position_source"] = "VizieR 2RXS"
                rate.provenance.extend(item.provenance)
                direct.items[index] = rate
                direct.evidence += (rate.provenance[0],)
        direct.outcome.query["count_rate_provider"] = "NADC MCP"
        return direct

    return search
