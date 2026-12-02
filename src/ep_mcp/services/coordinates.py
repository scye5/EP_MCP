"""Explicit frame transformations and spherical geometry for archive queries."""

import math

import astropy.units as u  # type: ignore[import-untyped]
from astropy.coordinates import FK5, ICRS, SkyCoord  # type: ignore[import-untyped]

from ep_mcp.models.archive import AngleUnit, Cone, EquatorialPosition, Frame


def _frame(name: Frame) -> FK5 | ICRS:
    if name == "FK5_J2000":
        return FK5(equinox="J2000")
    if name == "ICRS":
        return ICRS()
    raise ValueError("unsupported coordinate frame")


def _sky(position: EquatorialPosition) -> SkyCoord:
    return SkyCoord(
        position.ra_deg, position.dec_deg, unit=u.deg, frame=_frame(position.frame)
    )


def transform(position: EquatorialPosition, frame: Frame) -> EquatorialPosition:
    result = _sky(position).transform_to(_frame(frame))
    return EquatorialPosition(ra_deg=result.ra.deg, dec_deg=result.dec.deg, frame=frame)


def radius_in(cone: Cone, unit: AngleUnit) -> float:
    return float((cone.radius * u.Unit(cone.unit)).to_value(u.Unit(unit)))


def separation_arcsec(first: EquatorialPosition, second: EquatorialPosition) -> float:
    return float(_sky(first).icrs.separation(_sky(second).icrs).arcsec)


def propagate_transverse_motion(
    position: EquatorialPosition, pmra_mas_yr: float, pmdec_mas_yr: float, years: float
) -> EquatorialPosition:
    """Advance an ICRS direction with constant transverse velocity and zero radial motion.

    Gaia pmra already includes cos(dec). The spherical offset remains well defined
    across the RA wrap and at high declination.
    """
    angle = math.atan(
        math.radians(math.hypot(pmra_mas_yr, pmdec_mas_yr) * years / 3600000)
    )
    moved = _sky(position).icrs.directional_offset_by(
        math.atan2(pmra_mas_yr, pmdec_mas_yr) * u.rad, angle * u.rad
    )
    return EquatorialPosition(ra_deg=moved.ra.deg, dec_deg=moved.dec.deg, frame="ICRS")


def circles_intersect(first: Cone, second: Cone) -> bool:
    """Test geometric intersection of two closed circular regions on the sky."""
    distance = separation_arcsec(first.center, second.center)
    extent = radius_in(first, "arcsec") + radius_in(second, "arcsec")
    return distance <= extent or math.isclose(
        distance, extent, rel_tol=1e-14, abs_tol=1e-9
    )
