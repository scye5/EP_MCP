"""Summarize published OGIP responses without fitting or recalibration."""

import io
import re

import numpy as np
from astropy.io import fits
from pydantic import JsonValue

from ep_mcp.models.tdic import ProcessedProduct

RESPONSE_HEADERS = (
    "TELESCOP",
    "INSTRUME",
    "DETNAM",
    "OBS_ID",
    "FILTER",
    "DATAMODE",
    "GRADE",
    "GRADES",
    "EXTNAME",
    "HDUCLASS",
    "HDUCLAS1",
    "HDUCLAS2",
    "HDUCLAS3",
    "HDUVERS",
    "CHANTYPE",
    "DETCHANS",
    "CCLS0001",
    "CDTP0001",
    "CCNM0001",
    "CBD10001",
)
INCIDENT = ("ENERG_LO", "ENERG_HI")
CHANNEL = ("E_MIN", "E_MAX")


def _checked_header(
    header: fits.Header, query: ProcessedProduct
) -> dict[str, JsonValue]:
    for key, expected in (
        ("OBS_ID", query.obs_id),
        ("INSTRUME", query.instrument),
        ("DETNAM", query.detnam),
    ):
        if key not in header:
            continue
        value = str(header[key]).strip()
        if key == "DETNAM" and query.instrument == "FXT" and value in {"A", "B"}:
            value = f"FXT{value}"
        if value != expected:
            raise ValueError(f"Response identity mismatch in {key}.")
    return {
        key: header[key]
        for key in header
        if key in RESPONSE_HEADERS or re.fullmatch(r"(?:CBD\d{5}|CV(?:SD|ED|ST|ET)\d{4})", key)
    }


def response_summary(body: bytes, query: ProcessedProduct) -> dict[str, JsonValue]:
    """Keep incident model energies separate from detector-channel bounds."""
    primary_name = {"ARF": {"SPECRESP"}, "RMF": {"MATRIX", "SPECRESP MATRIX"}}[
        query.product_type
    ]
    axes: dict[str, JsonValue] = {}
    with fits.open(
        io.BytesIO(body), memmap=False, disable_image_compression=True
    ) as hdus:
        primary = _checked_header(hdus[0].header, query)
        for idx, hdu in enumerate(hdus):
            if idx > 32:
                raise ValueError("Too many response HDUs.")
            if not isinstance(hdu, fits.BinTableHDU):
                continue
            if hdu.name in primary_name:
                axis, (lo, hi) = "incident_energy", INCIDENT
            elif query.product_type == "RMF" and hdu.name == "EBOUNDS":
                axis, (lo, hi) = "channel_energy_bounds", CHANNEL
            else:
                continue
            header = _checked_header(hdu.header, query)
            rows, width = hdu.header["NAXIS2"], hdu.header["NAXIS1"]
            if (
                axis in axes
                or not 0 < rows * width <= len(body)
                or rows <= 0
                or width <= 0
            ):
                raise ValueError("Invalid response table dimensions or repeated axis.")
            if not {lo, hi}.issubset(hdu.columns.names):
                raise ValueError("Missing energy boundary columns.")
            # Read only fixed-width scalar energy columns, never the response matrix.
            if any(
                hdu.columns[key].format not in {"E", "D", "1E", "1D"}
                for key in (lo, hi)
            ):
                raise ValueError("Expected scalar floating-point energy columns.")
            if any(hdu.columns[key].unit != "keV" for key in (lo, hi)):
                raise ValueError("Expected explicitly declared keV axes.")
            lower, upper = (np.asarray(hdu.data[key]) for key in (lo, hi))
            if (
                lower.shape != (rows,)
                or upper.shape != (rows,)
                or not np.all(np.isfinite(lower) & np.isfinite(upper))
                or not np.all((lower >= 0) & (upper > lower))
            ):
                raise ValueError("Invalid numerical energy intervals.")
            axes[axis] = {
                "hdu": idx,
                "header": header,
                "columns": [lo, hi],
                "unit": "keV",
                "bins": rows,
                "min": float(np.min(lower)),
                "max": float(np.max(upper)),
            }
    if "incident_energy" not in axes:
        raise ValueError("No compatible incident-energy response axis.")
    return {
        "primary_header": primary,
        "axes": axes,
        "scope": "instrument_response_only",
    }
