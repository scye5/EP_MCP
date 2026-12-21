"""AllWISE Vega colours and candidate links, independent of host classification."""

import math
from datetime import datetime
from collections import defaultdict
from typing import Literal

from astropy import units as u  # type: ignore[import-untyped]
from astropy.coordinates import SkyCoord, search_around_sky  # type: ignore[import-untyped]
from pydantic import JsonValue

from ep_mcp.models import Record
from ep_mcp.models.remote_archive import ArchiveEvidence
from ep_mcp.services.association import AssociationResult

GUIDE = (
    "https://irsa.ipac.caltech.edu/data/WISE/docs/release/AllWISE/expsup/sec2_1a.html"
)


class Colour(Record):
    value_mag: float | None
    error_mag: float | None
    issues: list[str]


class Photometry(Record):
    source_id: str
    row_index: int
    ph_qual: str | None
    cc_flags: str | None
    ext_flg: str | None
    w1_w2: Colour
    w2_w3: Colour


class InfraredMatch(Record):
    photometry: Photometry
    catalogue: str
    record_id: str
    separation_arcsec: float
    ambiguous: bool
    wise_designation: bool
    search_radius_arcsec: float
    retrieved_at: datetime
    endpoint: str
    response_sha256: str | None


class InfraredAssessment(Record):
    policy: Literal["allwise-context-v1"] = "allwise-context-v1"
    reference: str = GUIDE
    radius_arcsec: float
    sources: list[Photometry]
    linked_groups: int
    assumptions: tuple[str, ...] = (
        "Profile-fit Vega magnitudes. Colour errors assume independent bands when both errors exist.",
        "Native catalogue positions compared as ICRS without common-epoch propagation.",
        "WISE-designated catalogue entries may repeat the same infrared detection. Cone edges can omit neighbours.",
        "Radius is a search window only. Positional neighbours do not establish identity or AGN activity.",
    )


def _number(x: JsonValue) -> float | None:
    if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x):
        return float(x)
    return None


def photometry(row: dict[str, JsonValue], index: int) -> Photometry:
    """Retain contaminated measurements for inspection, never subtract limits."""
    ph = row.get("ph_qual")
    cc = row.get("cc_flags")
    ext = row.get("ext_flg")
    quality = ph if isinstance(ph, str) else None
    flags = cc if isinstance(cc, str) else None
    extended = str(ext) if ext is not None else None

    def colour(first: int) -> Colour:
        values, errors, issues = [], [], []
        for i in (first, first + 1):
            code = quality[i - 1] if quality and len(quality) == 4 else "?"
            artifact = flags[i - 1] if flags and len(flags) == 4 else "?"
            mag = _number(row.get(f"w{i}_mag"))
            error = _number(row.get(f"w{i}_error"))
            if code not in ("A", "B", "C"):
                reason = {
                    "U": "upper_limit",
                    "X": "no_measurement",
                    "Z": "uncertain",
                }.get(code, "unknown_quality")
                issues.append(f"W{i}:{reason}")
            elif mag is None:
                issues.append(f"W{i}:missing")
            else:
                values.append(mag)
                if code != "A":
                    issues.append(f"W{i}:ph_qual={code}")
                if error is not None and error >= 0:
                    errors.append(error)
            if artifact != "0":
                reason = (
                    "possible_artifact"
                    if artifact in "DHOP"
                    else "contaminated"
                    if artifact in "dhop"
                    else "unknown_cc"
                )
                issues.append(f"W{i}:{reason}={artifact}")
        if extended != "0":
            issues.append("extension_unknown" if extended is None else "extension_flag")
        return Colour(
            value_mag=round(values[0] - values[1], 12) if len(values) == 2 else None,
            error_mag=math.hypot(*errors) if len(errors) == 2 else None,
            issues=issues,
        )

    return Photometry(
        source_id=str(row["source_id"]).strip(),
        row_index=index,
        ph_qual=quality,
        cc_flags=flags,
        ext_flg=extended,
        w1_w2=colour(1),
        w2_w3=colour(2),
    )


def associate_infrared(
    association: AssociationResult, evidence: ArchiveEvidence, radius: float
) -> tuple[InfraredAssessment, dict[int, list[InfraredMatch]]]:
    """Retain all spherical neighbours, including ambiguous and shared sources."""
    if evidence.lookup.dataset != "allwise" or not 0 < radius <= 30:
        raise ValueError("Expected AllWISE and a search window in (0,30] arcsec")
    rows = evidence.records
    sources = [photometry(row, i) for i, row in enumerate(rows)]
    report = InfraredAssessment(radius_arcsec=radius, sources=sources, linked_groups=0)
    positions = [
        (
            i,
            m.source.provenance[0],
            m.source.localization,
            (m.source.name or "").upper().startswith("WISE"),
        )
        for i, g in enumerate(association.alternatives)
        for m in g.measurements
        if m.source.localization is not None
        and m.source.provenance[0].provider in ("Gaia", "SIMBAD", "NED")
    ]
    if not positions or not rows:
        return report, {}
    catalogue = SkyCoord(
        [p.ra_deg for _, _, p, _ in positions],
        [p.dec_deg for _, _, p, _ in positions],
        unit="deg",
    )
    wise = SkyCoord([r["ra"] for r in rows], [r["dec"] for r in rows], unit="deg")
    left, right, seps, _ = search_around_sky(catalogue, wise, radius * u.arcsec)
    groups: dict[int, set[int]] = defaultdict(set)
    neighbours: dict[int, set[int]] = defaultdict(set)
    for a, b in zip(left, right):
        group = positions[a][0]
        groups[b].add(group)
        neighbours[group].add(b)
    links: dict[int, list[InfraredMatch]] = defaultdict(list)
    for a, b, sep in zip(left, right, seps.arcsec):
        group, origin, _, wise_name = positions[a]
        links[group].append(
            InfraredMatch(
                photometry=sources[b],
                catalogue=origin.provider,
                record_id=origin.record_id,
                separation_arcsec=float(sep),
                ambiguous=len(groups[b]) > 1 or len(neighbours[group]) > 1,
                wise_designation=wise_name,
                search_radius_arcsec=radius,
                retrieved_at=evidence.retrieved_at,
                endpoint=evidence.endpoint,
                response_sha256=evidence.response_sha256,
            )
        )
    for matches in links.values():
        matches.sort(
            key=lambda m: (m.separation_arcsec, m.photometry.source_id, m.record_id)
        )
    report.linked_groups = len(links)
    return report, dict(links)
