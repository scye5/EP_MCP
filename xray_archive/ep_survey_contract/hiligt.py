"""Parameters used by the ESA HiLIGT interactive client. One GET per mission."""

import math
from typing import Literal

HILIGT = "https://xmmuls.esac.esa.int/ULSnewservice_passthru"
MISSIONS = (
    "XMMpnt",
    "XMMslew",
    "XMMstacked",
    "SwiftXRT",
    "NuSTAR",
    "RosatPointedPSPC",
    "RosatPointedHRI",
    "RosatSurvey",
    "eROSITA",
    "Einstein",
    "Asca",
    "Integral",
    "ExosatLE",
    "ExosatME",
    "Ginga",
    "Ariel5",
    "Heao1",
    "Vela5B",
    "Uhuru",
    "Sax",
)


def request_parameters(
    ra_deg: float,
    dec_deg: float,
    mission: str = "XMMpnt",
    sigma: int = 3,
    power_law_slope: float = 1.7,
    nh_cm2: float = 3e20,
    blackbody_ev: int | None = None,
    use_catalogue: bool = True,
) -> dict[str, str | float | int]:
    """Query one HiLIGT mission per call for observations, detections and upper limits."""
    if not (0 <= ra_deg < 360 and -90 <= dec_deg <= 90):
        raise ValueError("expected equatorial coordinates in degrees")
    if not isinstance(use_catalogue, bool):
        raise ValueError("use_catalogue must be boolean")
    if mission not in MISSIONS:
        raise ValueError(f"Choose one of {', '.join(MISSIONS)}")
    if (
        type(sigma) is not int
        or sigma not in (1, 2, 3)
        or nh_cm2 not in (1e20, 3e20, 1e21)
    ):
        raise ValueError("Unsupported significance or absorption column")
    if power_law_slope not in (0.5, 1, 1.5, 1.7, 2, 2.5, 3, 3.5):
        raise ValueError("Unsupported HiLIGT power-law slope")
    column = {1e20: "1.0E20", 3e20: "3.0E20", 1e21: "1.0E21"}[nh_cm2]
    if blackbody_ev is not None and blackbody_ev not in (60, 100, 300, 1000):
        raise ValueError("Blackbody temperature must be 60, 100, 300 or 1000 eV")
    params: dict[str, str | float | int] = dict(
        mission=mission,
        ra=ra_deg,
        dec=dec_deg,
        label="target",
        bands="hard" if mission == "Ariel5" else "all",
        FORMAT="JSON",
        ulsig=sigma,
        model="plaw" if blackbody_ev is None else "bbody",
        specparam=power_law_slope if blackbody_ev is None else blackbody_ev / 1000,
        nh=column,
        usecat="yes" if use_catalogue else "no",
    )
    return params


def number(value: object) -> float | None:
    """Parse numeric cells with the null spellings used by the service."""
    if (
        value is None
        or isinstance(value, str)
        and value.strip().lower() in ("", "null")
    ):
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("invalid numeric cell")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("nonfinite measurement")
    return result


def measurement_kind(
    rate: float | None,
    limit: float | None,
    flux: float | None,
    flux_limit: float | None,
) -> Literal["detection", "upper_limit"]:
    """Identify the populated side of a returned observation row."""
    if rate is None or rate == 0 and limit is not None and limit > 0:
        if flux not in (None, 0) or limit is None and flux_limit is None:
            raise ValueError("missing or inconsistent upper-limit fields")
        return "upper_limit"
    if limit not in (None, 0) or flux_limit not in (None, 0):
        raise ValueError("ambiguous measured rate and upper limit")
    return "detection"
