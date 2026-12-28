"""Synthetic assertions for instrument calibration declarations."""

from ep_mcp.services.tdic_calibration_audit import inspect_calibration


def test_calibration_keeps_filter_namespaces_separate():
    pha = dict(
        DETNAM="FXTA",
        FILTER="01",
        DSTYP1="GRADE",
        DSVAL1="0:12",
        **{"DATE-OBS": "2040-03-17T03:00:01"},
    )
    headers = [
        {
            "DETNAM": "A",
            "FILTER": "01",
            "CBD50001": "GRADE(G0:12)",
            "CBD60001": "FILTER(0)",
            "CVSD0001": "2039-01-01",
        }
    ]
    checks, codes, dates = inspect_calibration(pha, headers)
    assert all(check.status == "match" for check in checks.values())
    assert checks["native_filter"].response_values == ["01"]
    assert codes == ["0"]
    assert dates.declared_start == "2039-01-01"
    assert dates.declared_end is None and dates.status == "unknown"
    headers[0]["CVED0001"] = "2040-02-01"
    assert inspect_calibration(pha, headers)[2].status == "outside"
    headers[0]["CVED0001"] = "2040-03-17"
    assert inspect_calibration(pha, headers)[2].status == "unknown"
    headers[0]["CVED0001"] = "2040-03-18"
    assert inspect_calibration(pha, headers)[2].status == "within_calendar_bounds"
    headers[0].pop("FILTER")
    assert inspect_calibration(pha, headers)[0]["native_filter"].status == "unknown"
