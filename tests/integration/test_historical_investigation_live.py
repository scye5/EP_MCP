"""Bounded, opt-in multi-archive investigation around 3C 273."""

import asyncio
import os

import pytest

from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.mission_tables import RosatCoverageProvider
from ep_mcp.adapters.xray_surveys import (
    ErositaLimitProvider,
    ErositaProvider,
    RosatProvider,
)
from ep_mcp.models import EnergyBand
from ep_mcp.models.archive import Cone, EquatorialPosition
from ep_mcp.services.history import investigate_history


@pytest.mark.skipif(
    os.getenv("EP_HISTORY_LIVE") != "1", reason="requires public X-ray archives"
)
@pytest.mark.parametrize("ep_candidate", [False, True], ids=["3c273", "SO3181393"])
def test_investigation(ep_candidate):
    region = Cone(
        center=(
            EquatorialPosition(ra_deg=77.663, dec_deg=16.517, frame="FK5_J2000")
            if ep_candidate
            else EquatorialPosition(ra_deg=187.2779, dec_deg=2.0524, frame="ICRS")
        ),
        radius=169.14 if ep_candidate else 90,
        unit="arcsec",
    )

    async def run():
        async with (
            RosatProvider() as rosat,
            ErositaProvider() as erosita,
            HiligtProvider("RosatSurvey") as rass,
            HiligtProvider("eROSITA") as erass,
            ErositaLimitProvider() as limit,
            RosatCoverageProvider() as coverage,
        ):
            return await investigate_history(
                region,
                [rosat, erosita, rass, erass, limit],
                coverage_providers=[coverage],
                target_band=EnergyBand(low_kev=0.5, high_kev=4 if ep_candidate else 2),
            )

    result = asyncio.run(run())
    assert all(q.query_complete for q in [*result.measurements, *result.coverage]), [
        (q.outcome.provider, q.outcome.status, q.outcome.detail)
        for q in [*result.measurements, *result.coverage]
    ]
    if ep_candidate:
        rosat, erosita, rass, erass, limits = result.measurements
        assert all(
            q.outcome.status == "empty" and q.outcome.coverage == "unknown"
            for q in (rosat, erosita)
        )
        assert any(m.kind == "detection" for m in rass.items)
        assert any(
            m.kind == "upper_limit" and "3 sigma" in m.confidence_convention
            for m in erass.items
        )
        assert len(limits.items) == 2 and all(
            m.confidence == 0.9987 for m in limits.items
        )
        assert all(b.status == "not_comparable" for b in result.band_estimates)
        return
    assert result.coverage[0].items
    group = next(g for g in result.groups if g.key == ("ROSAT", "RASS"))
    assert {m.provenance[0].provider for m in group.measurements} == {"ROSAT", "HiLIGT"}
    fit = next(b for b in result.band_estimates if b.status == "converted")
    assert fit.native.provenance[0].field_locator == "Fluxp" and 0 < fit.factor < 1
    assert fit.native.photon_index == pytest.approx(2.188, abs=0.001)
    print(
        f"2RXS Gamma={fit.native.photon_index}, native={fit.native.measurement.value:g}, "
        f"0.5–2 keV={fit.flux.value:g}, factor={fit.factor:.6g}"
    )
    print(
        [
            (
                q.outcome.provider,
                q.outcome.release,
                q.outcome.status,
                q.outcome.coverage,
                q.returned_count,
            )
            for q in [*result.measurements, *result.coverage]
        ]
    )
