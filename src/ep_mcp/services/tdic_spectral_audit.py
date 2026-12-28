"""Compare PHA headers to revalidated response files at archive scope."""

import re
from typing import Literal

from ep_mcp.models.tdic import (
    FXTSpectralAudit,
    ResponseLinkAudit,
    ResponseModeAudit,
    TDICRead,
)
from ep_mcp.services.tdic_calibration_audit import inspect_calibration


def _verified_product(
    reads: dict[str, TDICRead], label: str
) -> dict[str, object] | None:
    meta, sample = reads.get(label + "_metadata"), reads.get(label + "_sample")
    if not meta or not sample or not sample.content_provenance:
        return None
    data = meta.native.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        return None
    item = data[0]
    # A new manifest request occurs for content. A stale/different file cannot
    # contribute to the audit merely because the earlier metadata was valid.
    captured = sample.native.get("data")
    if not isinstance(captured, list) or item not in captured:
        return None
    return dict(item)


def _mode_values(headers: dict[str, object]) -> tuple[dict[str, str], list[str]]:
    """Retain reported DATAMODE and CALDB validity declarations by HDU."""
    keywords: dict[str, str] = {}
    modes: set[str] = set()
    for origin, header in headers.items():
        if not isinstance(header, dict):
            continue
        for key, value in header.items():
            if not isinstance(value, str):
                continue
            value = value.strip()
            if key == "DATAMODE":
                mode = value
            elif re.fullmatch(r"CBD\d{5}", key):
                match = re.fullmatch(r"DATAMODE\(([^()]*)\)", value, re.I)
                if not match:
                    continue
                mode = match[1]
            else:
                continue
            keywords[f"{origin}.{key}"] = value
            modes.update(
                part.strip().upper()
                for part in mode.split(",")
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,15}", part.strip())
                and part.strip().upper() not in {"ANY", "NONE", "UNKNOWN"}
            )
    return keywords, sorted(modes)


def _compare_modes(data: object, response: object) -> ResponseModeAudit:
    pha_headers: dict[str, object] = {}
    response_headers: dict[str, object] = {}
    if isinstance(data, dict):
        pha_headers = {
            "primary": data.get("primary_target"),
            "spectrum": data.get("header"),
        }
    if isinstance(response, dict):
        response_headers = {"primary": response.get("primary_header")}
        axes = response.get("axes")
        if isinstance(axes, dict):
            response_headers.update(
                (name, axis.get("header"))
                for name, axis in axes.items()
                if isinstance(axis, dict)
            )
    pha_keywords, pha_modes = _mode_values(pha_headers)
    response_keywords, response_modes = _mode_values(response_headers)
    status: Literal["match", "mismatch", "ambiguous", "unknown"] = "unknown"
    if len(pha_modes) > 1 or len(response_modes) > 1:
        status = "ambiguous"
    elif pha_modes and response_modes:
        status = "match" if pha_modes == response_modes else "mismatch"
    return ResponseModeAudit(
        pha_keywords=pha_keywords,
        response_keywords=response_keywords,
        pha_modes=pha_modes,
        response_modes=response_modes,
        status=status,
    )


def audit_spectral_products(reads: dict[str, TDICRead]) -> FXTSpectralAudit:
    """Report independent linkage for the ARF and RMF, preserving native references."""
    files = {
        typ: _verified_product(reads, "FXT_" + typ) for typ in ("PHA", "ARF", "RMF")
    }
    pha = files["PHA"]
    spectrum = reads.get("FXT_PHA_sample")
    data = spectrum.native.get("table") if spectrum else None
    header = data.get("header") if isinstance(data, dict) else None

    def compare(typ: str) -> ResponseLinkAudit:
        keyword = "ANCRFILE" if typ == "ARF" else "RESPFILE"
        raw = header.get(keyword) if isinstance(header, dict) else None
        ref = raw if isinstance(raw, str) else None
        response = files[typ]
        filename = response.get("filename") if response else None
        response_sample = reads.get("FXT_" + typ + "_sample")
        mode = _compare_modes(
            data, response_sample.native.get("response") if response_sample else None
        )
        audit = ResponseLinkAudit(
            mode=mode,
            fit_compatibility="mode_conflict"
            if mode.status == "mismatch" and pha and response
            else "unverified",
            pha_keyword=keyword,
            pha_reference=ref,
            archive_filename=filename if isinstance(filename, str) else None,
        )
        if pha is None or response is None:
            return audit
        native_response = (
            response_sample.native.get("response") if response_sample else None
        )
        if isinstance(header, dict) and isinstance(native_response, dict):
            headers = []
            primary = native_response.get("primary_header")
            if isinstance(primary, dict):
                headers.append(primary)
            axes = native_response.get("axes")
            if isinstance(axes, dict):
                headers.extend(
                    h
                    for axis in axes.values()
                    if isinstance(axis, dict)
                    and isinstance(h := axis.get("header"), dict)
                )
            audit.calibration, audit.caldb_filter_codes, audit.validity = (
                inspect_calibration(header, headers)
            )
        keys = ("obs_id", "instrument", "detnam", "level", "version")
        audit.selector_matches = all(pha.get(k) == response.get(k) for k in keys)
        if pha.get("archive_version") and response.get("archive_version"):
            audit.selector_matches &= (
                pha["archive_version"] == response["archive_version"]
            )
        if not audit.selector_matches:
            audit.status = "conflicting_selector"
        elif not ref or ref.strip().lower() in {"", "none", "null", "n/a"}:
            audit.status = "missing_reference"
        elif ref.strip() == filename:
            audit.status = "explicit_reference"
        else:
            audit.status = "different_reference"
        return audit

    return FXTSpectralAudit(
        files={
            typ: str(item["filename"])
            for typ, item in files.items()
            if item is not None and isinstance(item.get("filename"), str)
        },
        arf=compare("ARF"),
        rmf=compare("RMF"),
    )
