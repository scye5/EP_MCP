"""Closed-form energy-flux checks and offline investigation at a single position."""

import asyncio
import math
from pathlib import Path

import httpx
import pytest

from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.mission_tables import RosatCoverageProvider
from ep_mcp.adapters.xray_surveys import ErositaLimitProvider, ErositaProvider
from ep_mcp.models import EnergyBand, Provenance
from ep_mcp.models.archive import (
    Cone,
    EquatorialPosition,
    NativeQuantity,
    XRayMeasurement,
)
from ep_mcp.services.history import (
    HistoricalInvestigation,
    assemble_history,
    band_flux,
    investigate_history,
)

ROOT = Path(__file__).resolve().parents[2]
TARGET = EnergyBand(low_kev=1, high_kev=2)


def example(gamma):
    return XRayMeasurement(
        kind="upper_limit",
        quantity="energy_flux",
        measurement=NativeQuantity(value=12, unit="erg cm^-2 s^-1"),
        confidence=0.95,
        confidence_convention="one-sided, synthetic",
        band=EnergyBand(low_kev=0.5, high_kev=2),
        absorption="absorption corrected",
        spectral_model="power law",
        photon_index=gamma,
        provenance=[
            Provenance(
                evidence_id="synthetic",
                provider="fixture",
                record_id="example",
                retrieved_at="2026-12-02T00:00:00Z",
                field_locator="flux",
                extraction_method="invented benchmark",
            )
        ],
    )


@pytest.mark.parametrize(
    "gamma,factor", [(1, 2 / 3), (2, 0.5), (2 + 1e-12, 0.5), (3, 1 / 3)]
)
def test_band_integral(gamma, factor):
    m = example(gamma)
    derived = band_flux(m, TARGET)
    assert derived.status == "converted" and derived.factor == pytest.approx(factor)
    assert derived.flux.value == pytest.approx(12 * factor)
    assert derived.native.kind == "upper_limit" and derived.native.confidence == 0.95
    assert derived.native.confidence_convention == m.confidence_convention
    assert m.measurement.value == 12
    m.kind = "detection"
    m.measurement.error_minus, m.measurement.error_plus = 1, 3
    assert band_flux(m, TARGET).flux.error_plus == pytest.approx(3 * factor)
    assert band_flux(m, TARGET).flux.error_minus == pytest.approx(factor)


@pytest.mark.parametrize(
    "changes",
    [
        {"quantity": "count_rate"},
        {"absorption": "NH = 3e20 cm^-2"},
        {"photon_index": None},
        {"spectral_model": "blackbody"},
        {"band": None},
        {"band": EnergyBand(low_kev=1, high_kev=1.5)},
    ],
)
def test_insufficient_conversion_metadata(changes):
    m = example(2).model_copy(update=changes)
    r = band_flux(m, TARGET)
    assert r.status == "not_comparable" and r.flux is None and r.reason


def test_erosita_bright_neighbour_background_limit_is_not_comparable():
    native = example(2).model_copy(
        update={
            "mission": "eROSITA",
            "statistic": "smooth background",
            "quality_flags": ("near detected source",),
        }
    )
    result = band_flux(native, native.band)
    assert result.native == native and result.flux is None
    assert "hypothetical additional source" in result.reason


@pytest.mark.parametrize(
    "release,exposure,expected",
    [(False, 0, "outside_release"), (True, 0, "no_coverage"), (True, 50, "covered")],
)
def test_coverage_and_limit_confidence(release, exposure, expected):
    pos = EquatorialPosition(ra_deg=15.234, dec_deg=5.678, frame="ICRS")
    region = Cone(center=pos, radius=20, unit="arcsec")

    def file_transport(path):
        return httpx.MockTransport(
            lambda request: httpx.Response(200, content=path.read_bytes())
        )

    def limits(request):
        params = request.url.params
        return httpx.Response(
            200,
            json=dict(
                band=params["band"],
                dr_survey=params["dr_survey"],
                ra=float(params["ra"]),
                dec=float(params["dec"]),
                de_sky=release,
                Exposure=exposure,
                Flag_pos=1,
                UL_B=1e-12,
                UL_S=2e-12,
            ),
        )

    directory = ROOT / "xray_archive/fixtures"

    async def run():
        async with (
            HiligtProvider(
                "RosatSurvey", transport=file_transport(directory / "limit.json")
            ) as h,
            ErositaProvider(
                transport=file_transport(directory / "no_match.xml")
            ) as cat,
            ErositaLimitProvider(transport=httpx.MockTransport(limits)) as lim,
            RosatCoverageProvider(
                transport=file_transport(
                    ROOT / "tests/fixtures/mission_tables/rosmaster.xml"
                )
            ) as cov,
        ):
            return await investigate_history(
                region,
                [h, cat, lim],
                coverage_providers=[cov],
                target_band=EnergyBand(low_kev=0.2, high_kev=2),
            )

    result = HistoricalInvestigation.model_validate_json(
        asyncio.run(run()).model_dump_json()
    )
    h, cat, lim = result.measurements
    assert h.outcome.status == "nondetection"
    assert cat.outcome.status == "empty" and cat.outcome.coverage == "unknown"
    assert result.coverage[0].items and result.coverage[0].outcome.coverage == "unknown"
    assert lim.outcome.coverage == expected
    native = next(b for b in result.band_estimates if b.status == "native_band")
    assert (
        native.native.confidence is None
        and "3 sigma" in native.native.confidence_convention
    )
    assert math.isclose(native.flux.value, 3.4435681839e-13)
    # EP241107a-like FXT comparison against a synthetic soft-band limit.
    broad = EnergyBand(low_kev=0.5, high_kev=10)
    comparison = assemble_history(region, [h], [], broad)
    assert comparison.band_estimates[0].status == "not_comparable"
    assert comparison.band_estimates[0].flux is None
    assert any("Exclude energy_flux" in w for w in comparison.comparison_warnings())
    assert "target_band" in assemble_history(region, [h], [], None).comparison_warnings()[0]
    warnings = assemble_history(region, [h], [], native.band).comparison_warnings()
    assert all("Exclude energy_flux" not in w for w in warnings)
    if exposure:
        assert all(
            m.kind == "upper_limit"
            and m.confidence == 0.9987
            and m.confidence_convention == "one-sided 3 sigma"
            for m in lim.items
        )
        assert len(lim.items) == 2 and lim.items[0].statistic != lim.items[1].statistic
    else:
        assert lim.outcome.status == "empty" and not lim.items
