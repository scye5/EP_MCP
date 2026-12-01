"""Position-based archival X-ray queries. Coordinates are decimal degrees."""

import json
import math
from typing import Literal
from urllib.parse import urlencode
from urllib.request import urlopen
if __package__:
    from .ep_survey_contract import CATALOGS, VIZIER, catalogue_params, survey_rows
    from .ep_survey_contract.hiligt import HILIGT, MISSIONS as MISSIONS, measurement_kind, request_parameters
else:
    from ep_survey_contract.hiligt import HILIGT, MISSIONS as MISSIONS, measurement_kind, request_parameters
    from ep_survey_contract import CATALOGS, VIZIER, catalogue_params, survey_rows


def fetch(url, params):
    with urlopen(url + "?" + urlencode(params), timeout=120) as response:
        return response.read()


def position(ra, dec):
    if not (0 <= ra < 360 and -90 <= dec <= 90):
        raise ValueError("Expected RA in [0, 360) and Dec in [-90, 90] degrees")


def number(value):
    if value is None or str(value).strip().lower() in {"", "null"}:
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Non-finite archive measurement")
    return result


def query_survey(survey: Literal["rosat", "erosita"], ra_deg: float, dec_deg: float,
                 radius_arcsec: float = 90, limit: int = 100) -> dict:
    """Find nearby ROSAT 2RXS or eROSITA eRASS1 main sources, closest first."""
    position(ra_deg, dec_deg)
    if not 0 < radius_arcsec <= 648000 or type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("Expected a positive radius up to 180 degrees and limit of 1–1000")
    table, columns = CATALOGS[survey]
    params = catalogue_params(survey, ra_deg, dec_deg, radius_arcsec, limit)
    rows, overflow = survey_rows(fetch(VIZIER, params), survey)
    matches = []
    for values in rows:
        match = {"source": values[columns[0]], "ra_deg": float(values[columns[1]]),
                 "dec_deg": float(values[columns[2]]), "separation_arcsec": number(values["_r"])}
        if survey == "rosat":
            match.update(count_rate_cps=number(values["CRate"]), count_rate_error_cps=number(values["e_CRate"]),
                         absorption_corrected_pl_flux=number(values["Fluxp"]))
        else:
            match.update(flux=number(values["MLFlux1"]), flux_error=number(values["s_MLFlux1"]))
        matches.append(match)
    matches.sort(key=lambda item: item["separation_arcsec"])
    return {"catalogue": table, "band_keV": [0.1, 2.4] if survey == "rosat" else [0.2, 2.3],
            "flux_unit": "erg cm^-2 s^-1", "radius_arcsec": radius_arcsec,
            "truncated": overflow or len(matches) > limit, "matches": matches[:limit]}


def query_hiligt(ra_deg: float, dec_deg: float, mission: str = "XMMpnt",
                 sigma: int = 3, power_law_slope: float = 1.7, nh_cm2: float = 3e20,
                 blackbody_ev: int | None = None, use_catalogue: bool = True) -> dict:
    """Query one HiLIGT mission per call for observations, detections and upper limits."""
    params = request_parameters(ra_deg, dec_deg, mission, sigma, power_law_slope, nh_cm2, blackbody_ev, use_catalogue)
    rows = json.loads(fetch(HILIGT, params))
    if not isinstance(rows, list):
        raise ValueError("Expected HiLIGT observation list")
    observations = []
    for row in rows:
        status = row["_status"]
        if status == "NoDataFound":
            continue
        if status != "Ok":
            raise ValueError(f"HiLIGT {mission}: {status}")
        flux = number(row.get("_crate_flux"))
        upper = number(row.get("_ul_flux"))
        rate = number(row.get("_crate"))
        rate_limit = number(row.get("_ul"))
        kind = measurement_kind(rate, rate_limit, flux, upper)
        detected = kind == "detection"
        observations.append({"kind": kind, "model": row.get("_model"), "obsid": row["_obsid"], "instrument": row.get("_instrum"),
                             "start": row.get("_start_date"), "end": row.get("_end_date"),
                             "band_keV": [float(row["_elow"]), float(row["_ehigh"])],
                             "flux": flux if detected else None, "flux_error": number(row.get("_crate_flux_err")) if detected else None,
                             "count_rate_cps": rate if detected else None,
                             "count_rate_error_cps": number(row.get("_crate_err")) if detected else None,
                             "count_rate_upper_limit_cps": None if detected else rate_limit,
                             "flux_upper_limit": None if detected else upper, "sigma": number(row.get("_ulsig")),
                             "exposure_s": number(row.get("_exptime"))})
    return {"query": params, "flux_unit": "erg cm^-2 s^-1", "observations": observations}


if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("ep-xray-archive")
    server.tool()(query_survey)
    server.tool()(query_hiligt)
    server.run()
