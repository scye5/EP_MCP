"""Compare calibration declarations without selecting a replacement response."""

import re
from datetime import date

from pydantic import JsonValue

from ep_mcp.models.tdic import ResponseCalibrationCheck, ResponseValidityAudit


def _compare(pha: set[str], response: set[str]) -> ResponseCalibrationCheck:
    check = ResponseCalibrationCheck(
        pha_values=sorted(pha), response_values=sorted(response)
    )
    if len(pha) > 1 or len(response) > 1:
        check.status = "ambiguous"
    elif pha and response:
        check.status = "match" if pha == response else "mismatch"
    return check


def _values(headers: list[dict[str, JsonValue]], key: str) -> set[str]:
    return {
        str(h[key]).strip().upper()
        for h in headers
        if key in h and h[key] is not None and str(h[key]).strip()
    }


def _boundaries(headers: list[dict[str, JsonValue]], field: str) -> set[str]:
    values = set()
    for header in headers:
        for key, raw in header.items():
            if re.fullmatch(r"CBD\d{5}", key) and isinstance(raw, str):
                match = re.match(rf"^{field}\(([^()]*)\)", raw.strip(), re.I)
                if match:
                    values.add(match[1].strip().upper())
    return values


def _grades(raw: set[str]) -> set[str]:
    output = set()
    for value in raw:
        match = re.fullmatch(r"G?(\d{1,2})(?:\s*[:\-]\s*G?(\d{1,2}))?", value)
        if match:
            lo, hi = int(match[1]), int(match[2] or match[1])
            if lo <= hi:
                output.add(f"{lo}:{hi}")
    return output


def _date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def inspect_calibration(
    pha: dict[str, JsonValue], response: list[dict[str, JsonValue]]
) -> tuple[dict[str, ResponseCalibrationCheck], list[str], ResponseValidityAudit]:
    """Compare only same-namespace declarations and explicit calendar bounds."""
    detector_aliases = {"A": "FXTA", "B": "FXTB"}

    def detectors(headers: list[dict[str, JsonValue]]) -> set[str]:
        return {detector_aliases.get(v, v) for v in _values(headers, "DETNAM")}

    pha_grades = _values([pha], "GRADE") | _values([pha], "GRADES")
    for key, value in pha.items():
        if re.fullmatch(r"DSTYP\d+", key) and str(value).strip().upper() == "GRADE":
            pha_grades |= _values([pha], "DSVAL" + key[5:])
    response_grades = _values(response, "GRADE") | _values(response, "GRADES")
    response_grades |= _boundaries(response, "GRADE")
    checks = {
        "detector": _compare(detectors([pha]), detectors(response)),
        "native_filter": _compare(
            _values([pha], "FILTER"), _values(response, "FILTER")
        ),
        "grade": _compare(_grades(pha_grades), _grades(response_grades)),
    }
    observed = _date(pha.get("DATE-OBS"))
    starts, ends = (
        {
            _date(v)
            for h in response
            for k, v in h.items()
            if re.fullmatch(prefix + r"\d{4}", k)
        }
        for prefix in ("CVSD", "CVED")
    )
    start = next(iter(starts)) if len(starts) == 1 else None
    end = next(iter(ends)) if len(ends) == 1 else None
    validity = ResponseValidityAudit(
        observation_date=observed.isoformat() if observed else None,
        declared_start=start.isoformat() if start else None,
        declared_end=end.isoformat() if end else None,
    )
    if observed and (not start or not end or start <= end):
        if (start and observed < start) or (end and observed > end):
            validity.status = "outside"
        elif start and end and start < observed < end:
            validity.status = "within_calendar_bounds"
    return checks, sorted(_boundaries(response, "FILTER")), validity
