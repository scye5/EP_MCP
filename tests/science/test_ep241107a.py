"""Offline EP241107a replay. No TDIC record or native WXT defaults required."""

import pytest

from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.services.assessment import _luminosity
from ep_mcp.services.coordinates import separation_arcsec


def position(ra: float, dec: float) -> EquatorialPosition:
    return EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="FK5_J2000")


def test_fxt_localization_and_independent_host_centroid() -> None:
    # https://gcn.nasa.gov/circulars/38112 (10 arcsec, 90%, stat + sys)
    fxt = position(35.0085, 3.3329)
    # https://gcn.nasa.gov/circulars/38115
    optical = position(35 + 2.45 / 240, 3 + 1 / 3 + 2.2 / 3600)
    # https://doi.org/10.1093/mnras/staf2062 section 4.4
    host = position(35 + 2.40 / 240, 3 + 1 / 3 + 2.33 / 3600)
    assert separation_arcsec(fxt, optical) == pytest.approx(7.2, abs=0.02)
    # Published centroid coordinates are rounded. Paper reports ~0.83 arcsec.
    assert separation_arcsec(optical, host) == pytest.approx(0.76, abs=0.01)
    # Synthetic distractors approximating the reported field, no catalogue claims.
    star = position(35.006178, 3.332218)
    qso = position(35.007320, 3.354420)
    entry = position(35.0102033, 3.3339411)
    assert separation_arcsec(fxt, star) < 10 < separation_arcsec(fxt, qso)
    assert separation_arcsec(star, optical) > 15
    assert separation_arcsec(entry, optical) < 0.03
    assert separation_arcsec(entry, host) > 0.7


def test_published_peak_conditional_on_host_distance() -> None:
    # https://gcn.nasa.gov/circulars/38171 refined peak, 0.5–4 keV.
    # Assumed luminosity distance for numerical replay, no K correction.
    assert _luminosity(2537e6, 4.2e-9) == pytest.approx(3.23e48, rel=0.005)
