"""Read bounded scalar columns from processed TDIC FITS tables only."""

import io
import math

from astropy.io import fits
from pydantic import JsonValue

from ep_mcp.models.tdic import ProcessedProduct

KEYS = """
OBS_ID INSTRUME DETNAM HDUCLAS1 HDUCLAS2 HDUCLAS3 EXPOSURE TIMESYS TIMEUNIT
MJDREF MJDREFI MJDREFF TIMEZERO TIMEDEL TIMEPIXR TSTART TSTOP CHANTYPE DETCHANS
POISSERR STAT_ERR SYS_ERR E_MIN E_MAX EMIN EMAX ELOW EHIGH BAND ERRTYPE ERRCONF
BACKFILE RESPFILE ANCRFILE BACKSCAL AREASCAL FILTER DATAMODE DATE-OBS GRADE GRADES OBJECT RA_OBJ DEC_OBJ RA_PNT DEC_PNT RADECSYS RADESYS EQUINOX
""".split()


def _number(value: object) -> float | int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    raise ValueError("Expected scalar FITS numbers.")


def table_page(body: bytes, query: ProcessedProduct) -> dict[str, JsonValue]:
    """Keep native axes and units. No source association, calibration or fitting."""
    lc = query.product_type.endswith("LC")
    axis = "TIME" if lc else "CHANNEL"
    fields = [
        axis,
        "RATE",
        "COUNTS",
        "ERROR",
        "STAT_ERR",
        "SYS_ERR",
        "FRACEXP",
        "QUALITY",
        "GROUPING",
    ]
    with fits.open(
        io.BytesIO(body), memmap=False, disable_image_compression=True
    ) as hdus:
        for idx, hdu in enumerate(hdus):
            if idx > 32:
                break
            if not isinstance(hdu, fits.BinTableHDU):
                continue
            names = hdu.columns.names
            if axis not in names or not {"RATE", "COUNTS"}.intersection(names):
                continue
            header = hdu.header
            for key, expected in (
                ("OBS_ID", query.obs_id),
                ("INSTRUME", query.instrument),
                ("DETNAM", query.detnam),
            ):
                if any(
                    str(h[key]).strip() != expected
                    for h in (hdus[0].header, header)
                    if key in h
                ):
                    raise ValueError("FITS identity mismatch.")
            total = header["NAXIS2"]
            if not 0 <= total * header["NAXIS1"] <= len(body) or header["NAXIS1"] <= 0:
                raise ValueError("Invalid FITS table dimensions.")
            end = min(total, query.offset + query.limit)
            columns = [name for name in fields if name in names]
            rows = []
            if query.offset < end:
                data = hdu.data[query.offset : end]
                for row in data:
                    rows.append({name: _number(row[name].item()) for name in columns})
            return {
                "hdu": idx,
                "total_rows": total,
                "offset": query.offset,
                "next_offset": end if end < total else None,
                "header": {
                    k: header[k]
                    for k in header
                    if k in KEYS
                    or (k.startswith(("DSTYP", "DSVAL")) and k[5:].isdigit())
                },
                "primary_target": {
                    k: hdus[0].header[k]
                    for k in (
                        "OBJECT",
                        "RA_OBJ",
                        "DEC_OBJ",
                        "RADECSYS",
                        "RADESYS",
                        "EQUINOX",
                        "DATAMODE",
                    )
                    if k in hdus[0].header
                },
                "units": {name: hdu.columns[name].unit for name in columns},
                "rows": rows,
            }
    raise ValueError("No compatible numerical table.")
