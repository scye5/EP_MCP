"""WXT source-table helpers shared by the Demo C real-data example scripts.

The EP data-centre source table is not bundled; pass its CSV path with ``--csv``.
These helpers convert ``type=source`` rows into Demo C candidates. They never
invent a containment probability or a local source density: both stay ``None``
unless a caller supplies them explicitly (for assumption studies or once EPSC
confirms the convention).
"""

from __future__ import annotations

import ast
import csv
import statistics
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ep_mcp.models.screening import (
    CounterpartEntry,
    EvaluationCase,
    FieldContext,
    GroundTruth,
    ScreeningCandidate,
    ScreeningDataset,
    ScreeningLocalization,
    SimbadClassification,
    XRayProperties,
)

VERIFY_SOURCES = ("AT 2019wey", "X Per", "EP240309a")


def parse_tags(text: str) -> tuple[str, ...]:
    value = ast.literal_eval(text) if text.strip() else []
    if not isinstance(value, list):
        return ()
    return tuple(sorted(str(item) for item in value))


def parse_time(text: str) -> datetime:
    # EP data-centre table strings carry no timezone; keep the literal clock
    # time and declare UTC so the record stays schema-valid. Time is not used
    # by the current Demo C decision path.
    return datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def table_expectation(
    row: dict[str, str], tags: tuple[str, ...]
) -> tuple[str, str | None]:
    """Table-derived expectation; a mechanism check, not independent truth."""
    category = row["category"].strip()
    if category == "XRB":
        return "xrb_table", "known-XRB"
    if category == "CV":
        return "cv_table", "known-CV"
    if category == "AGN":
        return "agn_table", "excluded-AGN"
    if "stellar_flare" in tags:
        return "flare_tag", "excluded-flare"
    return "no_type_expectation", None


def table_ground_truth(row: dict[str, str], tags: tuple[str, ...]) -> tuple[str, str]:
    kind, expected = table_expectation(row, tags)
    if kind == "xrb_table":
        return "known_xrb", expected or "known-XRB"
    if kind == "cv_table":
        return "known_cv", expected or "known-CV"
    if kind == "agn_table":
        return "negative_agn", expected or "excluded-AGN"
    if kind == "flare_tag":
        return "negative_flare", expected or "excluded-flare"
    return "boundary", "insufficient"


def reference_counterpart(row: dict[str, str]) -> list[CounterpartEntry]:
    if not row["r_ra"].strip() or not row["r_dec"].strip():
        return []
    labels = [
        value
        for value in (row["category"].strip(), row["classification"].strip())
        if value
    ]
    simbad_name = row["simbad_name"].strip()
    return [
        CounterpartEntry(
            entry_id="ep-ref-1",
            catalog="EP WXT source-table reference counterpart",
            catalog_id=simbad_name or row["source_id"].strip() or row["src_name"],
            ra_deg=float(row["r_ra"]),
            dec_deg=float(row["r_dec"]),
            simbad=SimbadClassification(
                main_id=simbad_name or None,
                object_type=row["classification"].strip() or None,
                classifications=labels,
            ),
        )
    ]


def build_candidate(
    row: dict[str, str],
    *,
    blind: bool,
    confidence: float | None = None,
    density_per_deg2: float | None = None,
) -> ScreeningCandidate:
    tags = parse_tags(row["tags"])
    candidate_id = row["src_name"].strip()
    aliases = [row["id"].strip(), row["obs_id"].strip()]
    if blind:
        name = candidate_id
        flare_hit: bool | None = None
        counterparts: list[CounterpartEntry] = []
    else:
        simbad_name = row["simbad_name"].strip()
        name = simbad_name or candidate_id
        if simbad_name:
            aliases.append(simbad_name)
        flare_hit = "stellar_flare" in tags
        counterparts = reference_counterpart(row)
    return ScreeningCandidate(
        candidate_id=candidate_id,
        name=name,
        aliases=aliases,
        trigger_time=parse_time(row["obs_time"]),
        localization=ScreeningLocalization(
            ra_deg=float(row["ra"]),
            dec_deg=float(row["dec"]),
            radius_arcsec=float(row["pos_err"]) * 60.0,
            confidence=confidence,
            error_kind="unknown",
        ),
        xray=XRayProperties(instrument="WXT", flux_erg_cm2_s=float(row["flux"])),
        field=FieldContext(local_density_per_deg2=density_per_deg2),
        flare_hit=flare_hit,
        counterparts=counterparts,
    )


def provenance(blind: bool) -> str:
    common = (
        "Source table wxt_so_2026-11-16_2026-11-19(1).csv, type=source rows only "
        "(1236 CSV rows, 1006 type=source rows, 60 obs_id). "
        "pos_err is in arcmin and converted to radius_arcsec = pos_err * 60; the "
        "table states no containment probability, so confidence is null for every "
        "row (no 0.9 default). local_density_per_deg2 is null because the table "
        "contains no local background density. X-ray properties contain flux only: "
        "hardness ratio, duration_ks, flickering and spectra are absent. obs_time "
        "strings have no timezone and are stored as UTC literals. Table-derived "
        "expectations use category/classification/tags and are not independently "
        "audited ground truth."
    )
    if blind:
        return (
            common
            + " Blind view: tags, simbad_name, category/classification, aliases other "
            "than id/obs_id, flare_hit and reference counterpart coordinates are "
            "removed; only position, pos_err, flux, significance and obs_time remain."
        )
    return (
        common
        + " As-reported view: r_ra/r_dec, simbad_name and category/classification "
        "form one reference CounterpartEntry (official SIMBAD/Gaia/AllWISE/LAMOST/VSX "
        "queries are not re-run); the stellar_flare tag maps to flare_hit."
    )


def build_dataset(
    rows: list[dict[str, str]],
    *,
    blind: bool,
    confidence: float | None = None,
    density_per_deg2: float | None = None,
    dataset_id: str | None = None,
    version: str = "1.0",
) -> ScreeningDataset:
    suffix = "blind" if blind else "as-reported"
    cases = []
    for row in rows:
        tags = parse_tags(row["tags"])
        category, expected = table_ground_truth(row, tags)
        cases.append(
            EvaluationCase(
                candidate=build_candidate(
                    row,
                    blind=blind,
                    confidence=confidence,
                    density_per_deg2=density_per_deg2,
                ),
                evaluation=GroundTruth(
                    category=category,
                    expected_label=expected,
                    note="table-derived expectation, not independently audited ground truth",
                ),
            )
        )
    return ScreeningDataset(
        dataset_id=dataset_id
        or f"ep-wxt-2026-11-16_2026-11-19-{suffix}",
        version=version,
        synthetic=False,
        description=(
            "Real EP WXT source-table rows (type=source) screened by Demo C "
            f"({suffix} view)."
        ),
        provenance=provenance(blind),
        cases=cases,
    )


def load_csv_rows(csv_path: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return (all CSV rows, type=source rows) from an EP WXT source table."""
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    source_rows = [row for row in rows if row["type"] == "source"]
    ids = [row["src_name"].strip() for row in source_rows]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate src_name among type=source rows")
    return rows, source_rows


def source_table_summary(
    rows: list[dict[str, str]], source_rows: list[dict[str, str]], csv_name: str
) -> dict[str, Any]:
    tags = Counter(parse_tags(row["tags"]) for row in source_rows)
    pos_err = [float(row["pos_err"]) for row in source_rows]

    def _group(category: str) -> dict[str, Any]:
        selected = [row for row in source_rows if row["category"] == category]
        return {
            "rows": len(selected),
            "unique_simbad_names": len(
                {
                    row["simbad_name"].strip()
                    for row in selected
                    if row["simbad_name"].strip()
                }
            ),
            "with_reference_position": sum(
                bool(row["r_ra"].strip() and row["r_dec"].strip()) for row in selected
            ),
            "with_stellar_flare_tag": sum(
                "stellar_flare" in parse_tags(row["tags"]) for row in selected
            ),
        }

    return {
        "file_name": csv_name,
        "total_rows": len(rows),
        "type_counts": dict(Counter(row["type"] for row in rows)),
        "source_rows": len(source_rows),
        "obs_id_count": len({row["obs_id"] for row in source_rows}),
        "unique_src_name": len({row["src_name"] for row in source_rows}),
        "category_counts": dict(
            Counter(row["category"] for row in source_rows).most_common()
        ),
        "tag_counts": [
            {"tags": list(key), "n": count} for key, count in tags.most_common()
        ],
        "known_source_rows": sum(
            "known_source" in parse_tags(row["tags"]) for row in source_rows
        ),
        "stellar_flare_rows": sum(
            "stellar_flare" in parse_tags(row["tags"]) for row in source_rows
        ),
        "pos_err_arcmin": {
            "min": round(min(pos_err), 3),
            "median": round(statistics.median(pos_err), 3),
            "max": round(max(pos_err), 3),
        },
        "xrb": _group("XRB"),
        "cv": _group("CV"),
        "agn": _group("AGN"),
    }
