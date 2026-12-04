"""Reviewed numerical transcriptions from GCN 46316, 46317 and 46319.

The two GBM statistical uncertainties have unspecified containment. Their
systematic-inclusive HEALPix maps are separate products and are not evaluated.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from ep_mcp.adapters.table import load_table
from ep_mcp.models.archive import Cone, EquatorialPosition
from ep_mcp.models.observation import SourceContext
from ep_mcp.services.coordinates import circles_intersect, separation_arcsec
from ep_mcp.services.metadata import MetadataResolver

ROOT = Path(__file__).resolve().parents[2]


def position(ra: float, dec: float) -> EquatorialPosition:
    return EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="FK5_J2000")


@pytest.fixture(scope="module")
def wxt() -> Cone:
    path = ROOT / "data/wxt_so/wxt_so_shortcut.csv"
    if not path.is_file():
        pytest.skip("requires the maintainer-supplied local EP workbook")
    context = SourceContext(
        origin="local workbook",
        release=path.name,
        serializer="native",
        instrument="WXT",
        retrieved_at=datetime.now(UTC),
        synthetic=False,
    )
    rows = load_table(
        path, context, MetadataResolver(ROOT / "config/scientific_defaults.yaml")
    )
    (row,) = [r for r in rows if r.identity.id == "3181393"]
    loc = row.localization
    assert loc.radius_arcsec.value == 210
    assert loc.pos_err * 60 == pytest.approx(169.14)
    assert not loc.radius_arcsec.assumptions
    return Cone(
        center=position(loc.ra, loc.dec), radius=loc.radius_arcsec.value, unit="arcsec"
    )


def test_gcn_46316_fxt(wxt):
    # About 10 arcsec, 90% circular radius, including statistical and systematic errors.
    fxt = Cone(center=position(58.6230, -44.2932), radius=10, unit="arcsec")
    assert separation_arcsec(wxt.center, fxt.center) / 3600 == pytest.approx(
        63.2460, abs=0.0001
    )
    assert not circles_intersect(wxt, fxt)


@pytest.mark.parametrize(
    ("ra", "dec", "stat_deg", "expected_deg"),
    [
        pytest.param(172.9, 51.0, 7.7, 80.4522, id="GCN-46317"),
        pytest.param(272.2, 60.7, 14.7, 101.9020, id="GCN-46319"),
    ],
)
def test_gbm_reported_statistical_scale(wxt, ra, dec, stat_deg, expected_deg):
    separation_deg = separation_arcsec(wxt.center, position(ra, dec)) / 3600
    assert separation_deg == pytest.approx(expected_deg, abs=0.0001)
    # Compare angular scales only; the text gives no total confidence radius.
    assert separation_deg - wxt.radius / 3600 > stat_deg


@pytest.mark.parametrize(
    ("offset_arcmin", "intersects"), [(1, True), (2, True), (3, False)]
)
def test_circular_regions_across_ra_wrap(offset_arcmin, intersects):
    first = Cone(center=position(359.99, 0), radius=60, unit="arcsec")
    second = Cone(
        center=position((359.99 + offset_arcmin / 60) % 360, 0), radius=1, unit="arcmin"
    )
    assert circles_intersect(first, second) is intersects
