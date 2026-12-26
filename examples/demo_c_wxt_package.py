"""Parse EP WXT data-product packages into Demo C input and run screening.

The EP WXT downlink packages (``ep<obs_id>wxtCMOS<n>...zip``) are not bundled
with the repository. Each package holds a FITS source catalogue (``*.cat``,
``OBJECTS`` extension), optional per-source products (``sN.pha``, ``sN.lc``)
and a response matrix (``*.rmf``). This script converts every catalogue row
into one Demo C ``ScreeningCandidate`` and screens the resulting dataset
through an in-memory MCP session calling ``screen_ep_candidates``.

Mapping choices (no value is invented):

* ``RA``, ``DEC`` -> ``localization.ra_deg`` / ``dec_deg``.
* ``POS_ERR`` is in degrees (``TUNIT4 = deg``) and becomes
  ``radius_arcsec = POS_ERR * 3600``; the package states no containment
  probability, so ``confidence`` stays ``None``.
* ``hardness_ratio`` = (2-4 keV counts) / (0.5-2 keV counts) from ``sN.pha``
  folded through the RMF ``EBOUNDS`` channel-energy table. Rows without PHA/RMF
  keep ``hardness_ratio = None``.
* ``trigger_time`` is the observation ``DATE-OBS`` (UTC literal); it is an
  observation start, not a transient trigger time.
* ``flux_erg_cm2_s`` stays ``None`` (``NET_RATE`` is count/s; no spectral model
  or ARF flux conversion is attempted), ``duration_ks`` stays ``None``
  (``EXPTIME`` is exposure, not transient duration), ``flickering`` stays
  ``None``, ``local_density_per_deg2`` stays ``None``, no counterpart is
  invented and no flare tag exists in the package.

The script writes the parsed dataset JSON (the Demo C input format accepted by
``examples/screen_demo_c.py --dataset``), a report in JSON/Markdown and a
per-row CSV into ``benchmarks/demo_c/``.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from astropy.io import fits  # type: ignore[import-untyped]
from demo_c_real_comparison import DEFAULT_OUTPUT_DIR, _run_mode

from ep_mcp.models.screening import (
    EvaluationCase,
    FieldContext,
    GroundTruth,
    ScreeningCandidate,
    ScreeningDataset,
    ScreeningLocalization,
    XRayProperties,
)

SOFT_KEV = (0.5, 2.0)
HARD_KEV = (2.0, 4.0)
CAT_PATTERN = re.compile(r"ep(?P<obs>\d{11})wxt(?P<det>\d+)\.cat$")
CSV_COLUMNS = (
    "candidate_id",
    "package",
    "obs_id",
    "detector",
    "source_number",
    "ra_deg",
    "dec_deg",
    "pos_err_deg",
    "pos_err_arcmin",
    "radius_arcsec",
    "exptime_s",
    "net_rate_cps",
    "significance",
    "hardness_ratio",
    "soft_counts",
    "hard_counts",
    "imputed_confidence",
    "assumed_density_per_deg2",
    "package_null_label",
    "package_null_crossmatch",
    "assumed_filled_label",
    "assumed_filled_crossmatch",
    "assumed_filled_hard_rule",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _scalar(value: Any) -> Any:
    return value.item() if hasattr(value, "item") else value


def _read_catalog_members(zf: zipfile.ZipFile) -> list[str]:
    return sorted(
        name
        for name in zf.namelist()
        if not name.endswith("/") and CAT_PATTERN.search(Path(name).name)
    )


def _parse_date(value: Any) -> datetime:
    text = str(value).strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    else:
        parsed = parsed.astimezone(UTC)
    return parsed


def _ebounds(zf: zipfile.ZipFile, rmf_name: str) -> dict[int, tuple[float, float]]:
    with fits.open(io.BytesIO(zf.read(rmf_name))) as hdul:
        table = hdul["EBOUNDS"].data
        return {
            int(_scalar(row["CHANNEL"])): (
                float(_scalar(row["E_MIN"])),
                float(_scalar(row["E_MAX"])),
            )
            for row in table
        }


def _band_counts(
    channels: list[int],
    counts: list[float],
    bounds: dict[int, tuple[float, float]],
    low_kev: float,
    high_kev: float,
) -> float:
    total = 0.0
    for channel, value in zip(channels, counts):
        if channel not in bounds:
            continue
        e_min, e_max = bounds[channel]
        if e_min >= low_kev - 1e-6 and e_max <= high_kev + 1e-6:
            total += value
    return total


def _hardness(
    zf: zipfile.ZipFile, stem: str, number: int
) -> dict[str, Any] | None:
    pha_name = f"{stem}s{number}.pha"
    rmf_name = f"{stem}.rmf"
    names = set(zf.namelist())
    if pha_name not in names or rmf_name not in names:
        return None
    bounds = _ebounds(zf, rmf_name)
    with fits.open(io.BytesIO(zf.read(pha_name))) as hdul:
        table = hdul["SPECTRUM"].data
        channels = [int(_scalar(row["CHANNEL"])) for row in table]
        counts = [float(_scalar(row["COUNTS"])) for row in table]
    soft = _band_counts(channels, counts, bounds, *SOFT_KEV)
    hard = _band_counts(channels, counts, bounds, *HARD_KEV)
    return {
        "soft_counts": soft,
        "hard_counts": hard,
        "hardness_ratio": (hard / soft) if soft > 0 else None,
        "pha_file": pha_name,
        "rmf_file": rmf_name,
        "band_low_kev": SOFT_KEV[0],
        "band_high_kev": HARD_KEV[1],
        "soft_band_kev": list(SOFT_KEV),
        "hard_band_kev": list(HARD_KEV),
    }


def _lightcurve_stats(zf: zipfile.ZipFile, stem: str, number: int) -> dict[str, Any] | None:
    lc_name = f"{stem}s{number}.lc"
    if lc_name not in set(zf.namelist()):
        return None
    with fits.open(io.BytesIO(zf.read(lc_name))) as hdul:
        table = hdul["RATE"].data
        times = [float(_scalar(row["TIME"])) for row in table]
        rates = [float(_scalar(row["RATE"])) for row in table]
    if not rates:
        return None
    mean = sum(rates) / len(rates)
    variance = sum((rate - mean) ** 2 for rate in rates) / len(rates)
    return {
        "file": lc_name,
        "n_bins": len(rates),
        "time_span_s": round(max(times) - min(times), 3),
        "mean_rate_cps": round(mean, 6),
        "std_rate_cps": round(variance**0.5, 6),
        "max_rate_cps": round(max(rates), 6),
        "min_rate_cps": round(min(rates), 6),
        "zero_fraction": round(sum(1 for rate in rates if rate == 0) / len(rates), 4),
    }


def parse_wxt_zip(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return (package summary, detections) parsed from one WXT zip package."""
    with zipfile.ZipFile(path) as zf:
        cat_members = _read_catalog_members(zf)
        if not cat_members:
            raise ValueError(f"{path.name}: no ep<obs_id>wxt<n>.cat found")
        package: dict[str, Any] = {
            "file": path.name,
            "sha256": _sha256(path),
            "catalog_members": cat_members,
            "detectors": [],
        }
        detections: list[dict[str, Any]] = []
        for cat_name in cat_members:
            basename = Path(cat_name).name
            match = CAT_PATTERN.search(basename)
            assert match is not None
            obs_id = match.group("obs")
            detector = f"wxt{match.group('det')}"
            stem = basename[: -len(".cat")]
            with fits.open(io.BytesIO(zf.read(cat_name))) as hdul:
                header = hdul[0].header
                header_values = {
                    "obs_id": str(header.get("OBS_ID", obs_id)).strip(),
                    "date_obs": str(header.get("DATE-OBS", "")),
                    "date_end": str(header.get("DATE-END", "")),
                    "ra_pnt": header.get("RA_PNT"),
                    "dec_pnt": header.get("DEC_PNT"),
                    "pa_pnt": header.get("PA_PNT"),
                    "instrument": str(header.get("INSTRUME", "")),
                }
                names = hdul[1].columns.names if len(hdul) > 1 and hdul[1].columns else []
                rows: list[Any] = list(hdul[1].data) if names and hdul[1].data is not None else []
                package["detectors"].append(
                    {
                        "catalog_file": cat_name,
                        "detector": detector,
                        "obs_id": header_values["obs_id"],
                        "date_obs": header_values["date_obs"],
                        "date_end": header_values["date_end"],
                        "ra_pnt_deg": header_values["ra_pnt"],
                        "dec_pnt_deg": header_values["dec_pnt"],
                        "pa_pnt_deg": header_values["pa_pnt"],
                        "instrument": header_values["instrument"],
                        "rows": len(rows),
                        "has_rmf": f"{stem}.rmf" in set(zf.namelist()),
                    }
                )
                for row in rows:
                    number = int(_scalar(row["NUMBER"]))
                    pos_err_deg = float(_scalar(row["POS_ERR"]))
                    hardness = _hardness(zf, stem, number)
                    detection = {
                        "candidate_id": f"EP-WXT-{obs_id}-{match.group('det')}-{number}",
                        "package": path.name,
                        "package_sha256": package["sha256"],
                        "obs_id": obs_id,
                        "detector": detector,
                        "source_number": number,
                        "catalog_file": cat_name,
                        "date_obs": header_values["date_obs"],
                        "ra_deg": float(_scalar(row["RA"])),
                        "dec_deg": float(_scalar(row["DEC"])),
                        "pos_err_deg": pos_err_deg,
                        "pos_err_arcmin": round(pos_err_deg * 60.0, 4),
                        "radius_arcsec": round(pos_err_deg * 3600.0, 4),
                        "net_rate_cps": float(_scalar(row["NET_RATE"])),
                        "net_counts": float(_scalar(row["NET_COUNTS"])),
                        "bkg_counts": float(_scalar(row["BKG_COUNTS"])),
                        "exptime_s": float(_scalar(row["EXPTIME"])),
                        "significance": float(_scalar(row["SRC_SIGNIFICANCE"])),
                        "elongation": float(_scalar(row["ELONGATION"])),
                        "class_star": float(_scalar(row["CLASS_STAR"])),
                        "hardness": hardness,
                        "lightcurve": _lightcurve_stats(zf, stem, number),
                    }
                    detections.append(detection)
    return package, detections


def collect_packages(sources: list[Path]) -> list[Path]:
    files: list[Path] = []
    for source in sources:
        if source.is_dir():
            files.extend(sorted(source.glob("*wxt*.zip")))
        elif source.is_file():
            files.append(source)
        else:
            raise SystemExit(f"source not found: {source}")
    unique = sorted({path.resolve() for path in files})
    if not unique:
        raise SystemExit("no WXT package zip found")
    return unique


def build_dataset(
    detections: list[dict[str, Any]],
    packages: list[dict[str, Any]],
    *,
    confidence: float | None,
    density_per_deg2: float | None,
    dataset_id: str,
) -> ScreeningDataset:
    cases: list[EvaluationCase] = []
    for detection in detections:
        hardness = detection["hardness"] or {}
        candidate = ScreeningCandidate(
            candidate_id=detection["candidate_id"],
            name=None,
            aliases=[
                detection["obs_id"],
                detection["detector"],
                f"{detection['catalog_file']}#{detection['source_number']}",
            ],
            trigger_time=_parse_date(detection["date_obs"]),
            localization=ScreeningLocalization(
                ra_deg=detection["ra_deg"],
                dec_deg=detection["dec_deg"],
                radius_arcsec=detection["radius_arcsec"],
                confidence=confidence,
                error_kind="unknown",
            ),
            xray=XRayProperties(
                instrument="WXT",
                hardness_ratio=hardness.get("hardness_ratio"),
                band_low_kev=SOFT_KEV[0],
                band_high_kev=HARD_KEV[1],
            ),
            field=FieldContext(local_density_per_deg2=density_per_deg2),
            flare_hit=None,
            counterparts=[],
        )
        cases.append(
            EvaluationCase(
                candidate=candidate,
                evaluation=GroundTruth(
                    category="boundary",
                    expected_label="insufficient",
                    note=(
                        "WXT product-package detection used for screening-chain "
                        "validation; the package carries no type truth, flare tag "
                        "or reference counterpart."
                    ),
                ),
            )
        )
    package_lines = "; ".join(
        f"{item['file']} (sha256 {item['sha256'][:16]}…, "
        f"{len(item['detectors'])} detector catalogue(s), "
        f"{sum(det['rows'] for det in item['detectors'])} source row(s))"
        for item in packages
    )
    imputation = ""
    if confidence is not None or density_per_deg2 is not None:
        imputation = (
            " Assumption view only: confidence and local_density_per_deg2 were imputed "
            "by the script for evaluating the full matching/scoring path; they are not "
            "EPSC-confirmed values and not a measured density."
        )
    provenance = (
        f"EP WXT data-product packages parsed for Demo C: {package_lines}. "
        "OBJECTS table columns RA, DEC, POS_ERR (deg; radius_arcsec = POS_ERR * 3600) "
        "with no stated containment probability, so confidence is null unless imputed; "
        "NET_RATE (count/s), EXPTIME (s), SRC_SIGNIFICANCE, ELONGATION, CLASS_STAR. "
        "hardness_ratio = (2-4 keV counts) / (0.5-2 keV counts) from sN.pha folded "
        "through the RMF EBOUNDS channel-energy table; rows without PHA/RMF keep "
        "hardness_ratio null. trigger_time is the observation DATE-OBS (UTC literal), "
        "not a transient trigger time. flux_erg_cm2_s, duration_ks, flickering, "
        "local_density_per_deg2, flare_hit and counterparts are null/empty: the "
        "package has no energy flux calibration, transient duration, counterpart "
        "catalogue or alert tag. No type truth exists in the package; evaluation "
        "is boundary/insufficient for chain validation only." + imputation
    )
    return ScreeningDataset(
        dataset_id=dataset_id,
        version="1.0",
        synthetic=False,
        description=(
            f"EP WXT product-package detections ({len(detections)} rows across "
            f"{len(packages)} packages) converted to Demo C input and screened."
        ),
        provenance=provenance,
        cases=cases,
    )


def _summarize(stored: dict[str, Any]) -> dict[str, Any]:
    dossiers = stored["dossiers"]
    labels = {item["candidate"]["candidate_id"]: item["verdict"]["label"] for item in dossiers}
    decisions = {
        item["candidate"]["candidate_id"]: item["crossmatch"]["decision"]
        for item in dossiers
    }
    hard_rules = {
        item["candidate"]["candidate_id"]: item["verdict"]["hard_rule_id"]
        for item in dossiers
    }
    rows: list[dict[str, Any]] = []
    for item in dossiers:
        candidate_id = item["candidate"]["candidate_id"]
        features = item["features"]
        missing = sorted(
            {
                f"{record['feature']}:{','.join(record['fields'])}"
                for record in item["missing"]
            }
        )
        rows.append(
            {
                "candidate_id": candidate_id,
                "label": item["verdict"]["label"],
                "tier": item["verdict"]["tier"],
                "score_xrb": item["verdict"]["score_xrb"],
                "score_cv": item["verdict"]["score_cv"],
                "completeness_xrb": item["verdict"]["completeness_xrb"],
                "completeness_cv": item["verdict"]["completeness_cv"],
                "rank_score": item["verdict"]["rank_score"],
                "recommended_action": item["verdict"]["recommended_action"],
                "hard_rule_id": item["verdict"]["hard_rule_id"],
                "crossmatch_decision": item["crossmatch"]["decision"],
                "n_matches": item["crossmatch"]["n_within_radius"],
                "features": features,
                "evidence_rules": [record["rule_id"] for record in item["evidence"]],
                "missing": missing,
                "reasons": item["verdict"]["reasons"],
                "limitations": item["limitations"],
            }
        )
    label_counts: dict[str, int] = {}
    for label in sorted(labels.values()):
        label_counts[label] = label_counts.get(label, 0) + 1
    decision_counts: dict[str, int] = {}
    for decision in sorted(decisions.values()):
        decision_counts[decision] = decision_counts.get(decision, 0) + 1
    hard_counts: dict[str, int] = {}
    for value in sorted(hard_rules.values(), key=lambda item: item or "zzz"):
        key = value or "none"
        hard_counts[key] = hard_counts.get(key, 0) + 1
    typed = ("XRB-like", "CV-like", "ambiguous-type", "known-XRB", "known-CV")
    return {
        "dataset_id": stored["report"]["dataset_id"],
        "rules_version": stored["report"]["rules_version"],
        "synthetic": stored["report"]["synthetic"],
        "total": stored["report"]["total_candidates"],
        "returned": stored["report"]["returned"],
        "label_counts": label_counts,
        "crossmatch_decision_counts": decision_counts,
        "hard_rule_counts": hard_counts,
        "typed_label_count": sum(label_counts.get(label, 0) for label in typed),
        "rows": rows,
    }


def _fmt_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{key}×{value}" for key, value in counts.items()) or "-"


def _write_rows_csv(
    path: Path,
    detections: list[dict[str, Any]],
    null_rows: dict[str, dict[str, Any]],
    filled_rows: dict[str, dict[str, Any]],
    confidence: float,
    density: float,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        for detection in detections:
            candidate_id = detection["candidate_id"]
            hardness = detection["hardness"] or {}
            null_row = null_rows[candidate_id]
            filled_row = filled_rows[candidate_id]
            writer.writerow(
                [
                    candidate_id,
                    detection["package"],
                    detection["obs_id"],
                    detection["detector"],
                    detection["source_number"],
                    f"{detection['ra_deg']:.6f}",
                    f"{detection['dec_deg']:.6f}",
                    f"{detection['pos_err_deg']:.6f}",
                    detection["pos_err_arcmin"],
                    detection["radius_arcsec"],
                    detection["exptime_s"],
                    detection["net_rate_cps"],
                    detection["significance"],
                    ""
                    if hardness.get("hardness_ratio") is None
                    else f"{hardness['hardness_ratio']:.4f}",
                    "" if hardness.get("soft_counts") is None else hardness["soft_counts"],
                    "" if hardness.get("hard_counts") is None else hardness["hard_counts"],
                    f"{confidence:g}",
                    f"{density:g}",
                    null_row["label"],
                    null_row["crossmatch_decision"],
                    filled_row["label"],
                    filled_row["crossmatch_decision"],
                    filled_row["hard_rule_id"] or "",
                ]
            )


def _markdown(report: dict[str, Any]) -> str:
    assumptions = report["assumptions"]
    modes = report["modes"]
    lines = [
        "# Demo C WXT 数据包解析与筛选链路结果",
        "",
        f"- 数据包：{len(report['packages'])} 个 WXT 产品包，解析出 "
        f"{len(report['detections'])} 条源检测",
        f"- 规则版本：`{report['rules_version']}`；数据：`synthetic=false`",
        f"- 入口：{report['via']}",
        "- 口径：`POS_ERR` 为度，换算为 `radius_arcsec = POS_ERR × 3600`；"
        "包内未声明包含概率，原样视图 `confidence=null`；无能量通量定标、"
        "无暂现源持续时间、无对应体表、无耀发标签，对应字段留空。",
        "",
        "## 1. 解析的数据包",
        "",
        "| 文件 | SHA256（前 16 位） | 观测段 / obs_id | 探测器 | 目录行数 | 日期（UTC） |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for package in report["packages"]:
        for det in package["detectors"]:
            lines.append(
                f"| `{package['file']}` | `{package['sha256'][:16]}` | "
                f"{det['obs_id']} | {det['detector']} | {det['rows']} | "
                f"{det['date_obs']} |"
            )
    lines += [
        "",
        "## 2. 解析出的 Demo C 候选体",
        "",
        "| candidate_id | RA (°) | Dec (°) | 误差半径 (″) | NET_RATE (c/s) | 显著性 | 曝光 (s) | 硬度比 (2–4 / 0.5–2 keV) | 光变箱数 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for det in report["detections"]:
        hardness = det["hardness"]
        hr = (
            "-"
            if not hardness or hardness.get("hardness_ratio") is None
            else f"{hardness['hardness_ratio']:.3f}（{int(hardness['hard_counts'])}/"
            f"{int(hardness['soft_counts'])}）"
        )
        lc = det["lightcurve"]
        lines.append(
            f"| {det['candidate_id']} | {det['ra_deg']:.4f} | {det['dec_deg']:.4f} | "
            f"{det['radius_arcsec']:.1f} | {det['net_rate_cps']:.4f} | "
            f"{det['significance']:.2f} | {det['exptime_s']:.1f} | {hr} | "
            f"{lc['n_bins'] if lc else '-'} |"
        )
    lines += [
        "",
        "## 3. 筛选结果",
        "",
        "| 视图 | 口径 | 标签分布 | 匹配判定分布 | 硬规则 | 有类型标签行数 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for key, label in (
        ("package_null", "原样包（confidence=null，密度=null）"),
        (
            "assumed_filled",
            f"补值视图（confidence={assumptions['confidence']:g}，"
            f"密度={assumptions['density_per_deg2']:g} deg⁻²）",
        ),
    ):
        mode = modes[key]
        lines.append(
            f"| {key} | {label} | {_fmt_counts(mode['label_counts'])} | "
            f"{_fmt_counts(mode['crossmatch_decision_counts'])} | "
            f"{_fmt_counts(mode['hard_rule_counts'])} | {mode['typed_label_count']} |"
        )
    lines += [
        "",
        "### 逐候选体（原样包 / 补值视图）",
        "",
        "| candidate_id | 原样标签 | 原样匹配判定 | 补值标签 | 补值匹配判定 | 补值硬规则 | 得分（XRB / CV） | 缺失项数 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for det in report["detections"]:
        cid = det["candidate_id"]
        null_row = next(row for row in modes["package_null"]["rows"] if row["candidate_id"] == cid)
        filled_row = next(row for row in modes["assumed_filled"]["rows"] if row["candidate_id"] == cid)

        def _score(row: dict[str, Any]) -> str:
            xrb = row["score_xrb"]
            cv = row["score_cv"]
            if xrb is None and cv is None:
                return "-"
            return f"{'-' if xrb is None else f'{xrb:.2f}'} / {'-' if cv is None else f'{cv:.2f}'}"

        lines.append(
            f"| {cid} | {null_row['label']} | {null_row['crossmatch_decision']} | "
            f"{filled_row['label']} | {filled_row['crossmatch_decision']} | "
            f"{filled_row['hard_rule_id'] or 'none'} | {_score(filled_row)} | "
            f"{len(filled_row['missing'])} |"
        )
    lines += [
        "",
        "## 4. 发现",
        "",
    ]
    lines += [f"- {item}" for item in report["findings"]]
    lines += [
        "",
        "## 5. 限制",
        "",
    ]
    lines += [f"- {item}" for item in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


async def _build(
    sources: list[Path], confidence: float, density_per_deg2: float
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    package_paths = collect_packages(sources)
    packages: list[dict[str, Any]] = []
    detections: list[dict[str, Any]] = []
    for path in package_paths:
        package, parsed = parse_wxt_zip(path)
        packages.append(package)
        detections.extend(parsed)
    if not detections:
        raise SystemExit("WXT packages contain no source rows")
    detections.sort(key=lambda item: item["candidate_id"])

    null_dataset = build_dataset(
        detections,
        packages,
        confidence=None,
        density_per_deg2=None,
        dataset_id="ep-wxt-package-null",
    )
    filled_dataset = build_dataset(
        detections,
        packages,
        confidence=confidence,
        density_per_deg2=density_per_deg2,
        dataset_id=f"ep-wxt-package-c{confidence:.2f}-n{density_per_deg2:g}",
    )
    null_stored = await _run_mode(null_dataset)
    filled_stored = await _run_mode(filled_dataset)
    null_mode = _summarize(null_stored)
    filled_mode = _summarize(filled_stored)

    hardness_values = [
        det["hardness"]["hardness_ratio"]
        for det in detections
        if det["hardness"] and det["hardness"]["hardness_ratio"] is not None
    ]
    with_products = sum(1 for det in detections if det["hardness"] is not None)
    p_chances = [
        row["features"]["F00"]["p_chance"]
        for row in filled_mode["rows"]
        if "p_chance" in row["features"].get("F00", {})
    ]
    if filled_mode["label_counts"] == {"insufficient": len(detections)}:
        filled_sentence = (
            f"补值视图（confidence={confidence:g}、密度={density_per_deg2:g} deg⁻²）："
            f"标签分布 {_fmt_counts(filled_mode['label_counts'])}，匹配判定 "
            f"{_fmt_counts(filled_mode['crossmatch_decision_counts'])}，"
            f"硬规则 {_fmt_counts(filled_mode['hard_rule_counts'])}，"
            f"有类型标签 {filled_mode['typed_label_count']} 行"
            + (
                f"；F00.p_chance 范围 {min(p_chances):.3f}–{max(p_chances):.3f}"
                if p_chances
                else ""
            )
            + "。包内没有对应体与多波段信息，补 confidence/密度只能走到匹配层；"
            "S4（机会对齐概率过高，或无光学/红外对应体且无深空上限）与特征缺失使全部候选体仍为 insufficient。"
        )
    else:
        filled_sentence = (
            f"补值视图（confidence={confidence:g}、密度={density_per_deg2:g} deg⁻²）："
            f"标签分布 {_fmt_counts(filled_mode['label_counts'])}，匹配判定 "
            f"{_fmt_counts(filled_mode['crossmatch_decision_counts'])}，"
            f"硬规则 {_fmt_counts(filled_mode['hard_rule_counts'])}，"
            f"有类型标签 {filled_mode['typed_label_count']} 行。"
        )
    findings = [
        f"解析出 {len(packages)} 个数据包、{len(detections)} 条源检测；"
        f"{with_products} 条有 PHA/RMF 可计算硬度比"
        + (
            f"（范围 {min(hardness_values):.3f}–{max(hardness_values):.3f}）"
            if hardness_values
            else ""
        )
        + "。",
        f"原样包视图（confidence=null）：标签分布 {_fmt_counts(null_mode['label_counts'])}，"
        f"匹配判定 {_fmt_counts(null_mode['crossmatch_decision_counts'])}；"
        "按既定契约，定位包含概率未定时不做对应体匹配、不给出类型标签。",
        filled_sentence,
        "链路已实测跑通：WXT zip → FITS 目录/光谱/光变 → Demo C 数据集 JSON → "
        "MCP screen_ep_candidates → 筛选结果与逐条档案；生成的 dataset JSON 可直接传给 "
        "examples/screen_demo_c.py --dataset。",
    ]
    limitations = [
        "WXT 产品包只提供源检测与计数率；flux_erg_cm2_s 需要能谱模型/ARF 定标，未换算。",
        "EXPTIME 是观测曝光而非暂现源持续时间，duration_ks 留空；单源光变统计仅作诊断，未映射 flickering。",
        "硬度比是 sN.pha 原始计数比 (2–4 keV)/(0.5–2 keV)，未扣除背景谱、未做 ARF/RMF 拟合，仅作为 F02 输入特征。",
        "trigger_time 取观测 DATE-OBS（UTC），不是警报触发时刻。",
        f"补值视图的 confidence={confidence:g} 为已确认口径（pos_err 为 90% 包含半径，"
        "角分；包内 POS_ERR 以度给出，×3600 后为同一尺度）；"
        f"密度 {density_per_deg2:g} deg⁻² 为示意值，不是实测密度，不是准确率。",
        f"样本仅来自 {len(packages)} 个数据包、{len(detections)} 条源检测，且包内无独立真值标签，不能给出准确率结论。",
        "原始 WXT 压缩包不入库；脚本通过 --source 读取，逐行明细写入 wxt_package_rows.csv。",
    ]
    assumptions = {
        "confidence": confidence,
        "density_per_deg2": density_per_deg2,
        "notice": (
            "假设情景：局地源密度由脚本代入（示意值）；confidence 采用已确认口径 0.90"
            "（pos_err 为角分、90% 包含半径）。不是实测密度、不是准确率。"
        ),
    }
    report = {
        "demo": "demo-c-wxt-package",
        "synthetic": False,
        "via": "MCP screen_ep_candidates (in-memory session, package-derived repository)",
        "rules_version": null_mode["rules_version"],
        "packages": packages,
        "detections": detections,
        "assumptions": assumptions,
        "modes": {"package_null": null_mode, "assumed_filled": filled_mode},
        "findings": findings,
        "limitations": limitations,
    }
    return report, detections, packages


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        nargs="+",
        required=True,
        help="WXT package zip file(s) or a directory containing *wxt*.zip files.",
    )
    parser.add_argument(
        "--confidence",
        type=float,
        default=0.9,
        help="Containment probability of POS_ERR (confirmed 0.90); overrides for sensitivity.",
    )
    parser.add_argument(
        "--density-per-deg2",
        type=float,
        default=100.0,
        help="Assumed local source density for the illustrative filled view.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for wxt_package_dataset.json, report.{json,md} and rows CSV.",
    )
    args = parser.parse_args()
    if not 0 < args.confidence < 1:
        raise SystemExit("confidence must lie strictly between 0 and 1")
    if args.density_per_deg2 <= 0:
        raise SystemExit("density-per-deg2 must be positive")
    report, detections, packages = asyncio.run(
        _build(args.source, args.confidence, args.density_per_deg2)
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = args.output_dir / "wxt_package_dataset.json"
    json_path = args.output_dir / "wxt_package_report.json"
    md_path = args.output_dir / "wxt_package_report.md"
    rows_path = args.output_dir / "wxt_package_rows.csv"
    null_dataset = build_dataset(
        detections,
        packages,
        confidence=None,
        density_per_deg2=None,
        dataset_id="ep-wxt-package-null",
    )
    dataset_path.write_text(
        json.dumps(null_dataset.model_dump(mode="json"), ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    null_rows = {row["candidate_id"]: row for row in report["modes"]["package_null"]["rows"]}
    filled_rows = {
        row["candidate_id"]: row for row in report["modes"]["assumed_filled"]["rows"]
    }
    _write_rows_csv(
        rows_path,
        detections,
        null_rows,
        filled_rows,
        report["assumptions"]["confidence"],
        report["assumptions"]["density_per_deg2"],
    )
    null_mode = report["modes"]["package_null"]
    filled_mode = report["modes"]["assumed_filled"]
    print(
        f"parsed {len(packages)} packages, {len(detections)} detections; "
        f"null view: {null_mode['label_counts']}; "
        f"assumed filled view: {filled_mode['label_counts']}"
    )
    print(f"saved {dataset_path}")
    print(f"saved {json_path}")
    print(f"saved {md_path}")
    print(f"saved {rows_path}")


if __name__ == "__main__":
    main()
