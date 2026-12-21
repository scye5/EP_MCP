"""Opt-in known-object controls. Literature cuts here are diagnostics, not policy."""

import argparse
import asyncio
import json
import math
from datetime import UTC, datetime
from typing import Any

from ep_mcp.adapters.nadc import _request
from ep_mcp.adapters.remote_archive import arguments, remote
from ep_mcp.adapters.simbad import AsyncSimbadProvider
from ep_mcp.models.archive import Counterpart, EquatorialPosition
from ep_mcp.models.remote_archive import ArchiveLookup
from ep_mcp.services.assessment import _assess_group
from ep_mcp.services.association import Association, PositionEstimate
from ep_mcp.services.infrared import photometry

CONTROLS = (
    "3C 273",
    "Mrk 421",
    "3C 279",
    "PG 1116+215",
    "HD 14784",
    "HD 29501",
    "WASP-12",
    "Kepler-10",
    "HAT-P-11",
)


def diagnostics(row: dict[str, Any]) -> dict[str, bool | None]:
    """Vega colour boundaries only. Do not claim full paper sample membership."""
    p = photometry(row, 0)
    y, x = p.w1_w2.value_mag, p.w2_w3.value_mag
    clean = y is not None and p.cc_flags is not None and p.cc_flags[:2] == "00"
    w2 = row["w2_mag"]
    result: dict[str, bool | None] = {
        "stern_colour": None,
        "assef_r90_colour": None,
        "mateos_wedge": None,
    }
    if not clean or y is None:
        return result
    # Stern+ 2012, COSMOS 10-sigma depth (approximate).
    if w2 <= 15.05 and (row.get("w2_snr") or 0) >= 10:
        result["stern_colour"] = y >= 0.8
    # Assef+ 2018 eq. 4 and section 3. No survey footprint masks applied.
    if (
        p.ext_flg == "0"
        and row["w1_mag"] > 8
        and w2 > 7
        and (row.get("w1_snr") or 0) > 3
        and (row.get("w2_snr") or 0) > 5
    ):
        result["assef_r90_colour"] = y > 0.650 * math.exp(
            0.153 * max(w2 - 13.86, 0) ** 2
        )
    # Mateos+ 2012 eqs. 3-4. Exclude flagged bands.
    if (
        x is not None
        and p.cc_flags
        and p.cc_flags[:3] == "000"
        and all((row.get(f"w{i}_snr") or 0) > 5 for i in range(1, 4))
    ):
        result["mateos_wedge"] = (
            0.315 * x - 0.222 < y < 0.315 * x + 0.796 and y > -3.172 * x + 7.624
        )
    return result


async def compare(source: Counterpart) -> dict[str, Any]:
    """Compare the actual EP host assessment with NADC on a unique common row."""
    loc = source.localization
    if loc is None:
        raise ValueError("No position")
    pos = EquatorialPosition(ra_deg=loc.ra_deg, dec_deg=loc.dec_deg, frame="ICRS")
    query = ArchiveLookup(dataset="allwise", position=pos, radius_arcsec=3.0)
    data = await remote(query)
    detection = json.loads(await _request(arguments(query), "detect_agn_allwise"))
    if detection["code"] != 200:
        raise ValueError("Detection failed")
    result = detection["data"]
    (row,) = data.records
    (other,) = result["all_sources"]
    if (
        str(row["source_id"]).strip() != other["source_id"].strip()
        or any(
            row[k] != other[k]
            for k in ("w1_mag", "w2_mag", "w3_mag", "cc_flags", "ph_qual")
        )
        or result["summary"]["total_sources"] != 1
    ):
        raise ValueError("Different source or photometry")
    group = Association(
        identifiers=[source.name or "unknown"],
        measurements=[PositionEstimate(source=source, icrs=pos)],
    )
    _, host = _assess_group(group, None, None, None, None, None, None, None)
    return dict(
        retrieved_at=datetime.now(UTC).isoformat(),
        position=pos.model_dump(),
        identifier=source.name,
        otype=source.object_type,
        ep_host=host.host_agn_status,
        ep_event=host.transient_agn_assessment,
        source=source.provenance[0].model_dump(mode="json"),
        photometry=photometry(row, 0).model_dump(),
        diagnostics=diagnostics(row),
        measurement=row,
        nadc=result,
    )


async def run() -> None:
    async with AsyncSimbadProvider() as simbad:
        for name in CONTROLS:
            try:
                async with asyncio.timeout(60):
                    (source,) = (await simbad.resolve_name(name)).items
                    report = await compare(source)
            except Exception as exc:
                report = {"error": type(exc).__name__}
            print(json.dumps(dict(name=name, **report), allow_nan=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.parse_args()
    asyncio.run(run())
