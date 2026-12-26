"""Calibrate EP-WXT positional errors against official FXT main-source positions.

The three FXT observations that have official source-list rows are used as
anchors (one main source per observation: the highest-SNR FXTA detection).
Available WXT detections come from the EP data-centre WXT source-table export
(``pos_err`` in arcmin, 90% radius) and from WXT single-source packages
(``POS_ERR`` in degrees, also a 90% radius).

For each anchor a WXT detection is accepted as its counterpart only when both

* angular separation ``theta <= search_radius_factor * pos_err`` and
* ``|t_WXT - t_FXT| <= max_time_gap_hours``

hold; the nearest angular separation wins.  Matched pairs give ``q = theta /
pos_err``.  If ``pos_err`` were a correct circular 90% radius, matched pairs
would have a containment fraction near 0.90, a median ``q`` near 0.548 (a 2D
Rayleigh median of 1.177 sigma with sigma = pos_err / 2.146) and a 90th
percentile of ``q`` near 1.0.

The script runs on whatever WXT data exist.  When no WXT detection covers the
FXT epochs and fields it reports zero pairs and marks the calibration as not
computable instead of inventing a scale factor.

Outputs: ``benchmarks/wxt_error_calibration/{report.json,report.md,pairs.csv}``.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "wxt_error_calibration"
DEFAULT_WXT_TABLE = ROOT.parent / "wxt_so_2026-11-16_2026-11-19(2).csv"
DEFAULT_WXT_PACKAGE_DIR = ROOT.parent / "ep date"
TARGET_NAMES = {
    "06800001993": "EP J0547+4627",
    "06800001998": "EP261220b",
    "08500000710": "EP261221a",
    "11916657371": "2RXS J171234.9+710741",
}
PAIR_COLUMNS = (
    "obs_id",
    "target_name",
    "fxt_name",
    "fxt_ra_deg",
    "fxt_dec_deg",
    "fxt_time_utc",
    "wxt_origin",
    "wxt_obs_id",
    "wxt_name",
    "wxt_ra_deg",
    "wxt_dec_deg",
    "pos_err_arcsec",
    "sep_arcsec",
    "q",
    "contained_90",
    "time_gap_hours",
)
EXPECTED_IF_90PCT = {
    "containment_within_pos_err": 0.90,
    "median_q": round(1.1774 / 2.1460, 4),
    "q90": 1.0,
}


def _grid_sep(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Great-circle separation in degrees between Nx2 and Mx2 (ra, dec) arrays."""
    ra1 = np.radians(a[:, 0])[:, None]
    dec1 = np.radians(a[:, 1])[:, None]
    ra2 = np.radians(b[:, 0])[None, :]
    dec2 = np.radians(b[:, 1])[None, :]
    cosd = np.sin(dec1) * np.sin(dec2) + np.cos(dec1) * np.cos(dec2) * np.cos(ra1 - ra2)
    return np.degrees(np.arccos(np.clip(cosd, -1.0, 1.0)))


def _to_float(value: str | None) -> float | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_time(text: str | None) -> datetime | None:
    value = (text or "").strip().replace("Z", "")
    if not value:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
    ):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def read_fxt_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            obs_info = (row.get("Obs Info") or "").strip()
            if len(obs_info) < 15 or not obs_info[:11].isdigit():
                continue
            rows.append(
                {
                    "obs_id": obs_info[:11],
                    "detector": obs_info[11:15],
                    "name": (row.get("Name") or "").strip(),
                    "target_name": (row.get("Target Name") or "").strip(),
                    "time": (row.get("Obs Start Time (UTC)") or "").strip(),
                    "ra": float(row["RA"]),
                    "dec": float(row["Dec"]),
                    "ra_err": _to_float(row.get("RA Err<br>(arcsec)")),
                    "dec_err": _to_float(row.get("Dec Err<br>(arcsec)")),
                    "snr": _to_float(row.get("SNR")),
                }
            )
    return rows


def select_anchors(
    fxt_rows: list[dict[str, Any]], obs_ids: list[str] | None = None
) -> list[dict[str, Any]]:
    """One anchor per selected obs_id: the highest-SNR FXTA source, plus the FXTB check."""
    by_obs_det: dict[tuple[str, str], list[dict[str, Any]]] = {}
    wanted = set(obs_ids) if obs_ids else None
    for row in fxt_rows:
        if wanted is not None and row["obs_id"] not in wanted:
            continue
        by_obs_det.setdefault((row["obs_id"], row["detector"]), []).append(row)
    anchors: list[dict[str, Any]] = []
    for obs_id in sorted({key[0] for key in by_obs_det}):
        rows_a = by_obs_det.get((obs_id, "FXTA")) or by_obs_det.get((obs_id, "FXTB"), [])
        if not rows_a:
            continue
        main_a = max(rows_a, key=lambda item: item["snr"] or 0.0)
        rows_b = by_obs_det.get((obs_id, "FXTB"), [])
        main_b = max(rows_b, key=lambda item: item["snr"] or 0.0) if rows_b else None
        ab_sep = None
        if main_b is not None:
            ab_sep = float(
                _grid_sep(
                    np.array([[main_a["ra"], main_a["dec"]]]),
                    np.array([[main_b["ra"], main_b["dec"]]]),
                )[0, 0]
                * 3600.0
            )
        anchors.append(
            {
                "obs_id": obs_id,
                "target_name": TARGET_NAMES.get(obs_id, main_a["target_name"]),
                "name": main_a["name"],
                "time_utc": main_a["time"],
                "time": _parse_time(main_a["time"]),
                "ra": main_a["ra"],
                "dec": main_a["dec"],
                "ra_err": main_a["ra_err"],
                "dec_err": main_a["dec_err"],
                "snr": main_a["snr"],
                "fxtb_name": main_b["name"] if main_b else None,
                "fxtb_snr": main_b["snr"] if main_b else None,
                "ab_sep_arcsec": round(ab_sep, 2) if ab_sep is not None else None,
            }
        )
    anchors.sort(key=lambda item: item["time"] or datetime.min)
    return anchors


def read_wxt_table(path: Path) -> list[dict[str, Any]]:
    detections: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            ra = _to_float(row.get("ra"))
            dec = _to_float(row.get("dec"))
            pos_err = _to_float(row.get("pos_err"))
            time = _parse_time(row.get("obs_time"))
            if ra is None or dec is None or pos_err is None or time is None:
                continue
            detections.append(
                {
                    "origin": "table",
                    "file": path.name,
                    "obs_id": (row.get("obs_id") or "").strip(),
                    "name": (row.get("src_name") or "").strip(),
                    "time_utc": (row.get("obs_time") or "").strip(),
                    "time": time,
                    "ra": ra,
                    "dec": dec,
                    "pos_err_arcsec": round(pos_err * 60.0, 3),
                    "significance": _to_float(row.get("significance")),
                }
            )
    return detections


def read_wxt_packages(paths: list[Path]) -> list[dict[str, Any]]:
    from demo_c_wxt_package import parse_wxt_zip

    detections: list[dict[str, Any]] = []
    for path in sorted({p.resolve() for p in paths}):
        _, rows = parse_wxt_zip(path)
        for item in rows:
            time = _parse_time(item.get("date_obs"))
            if time is None:
                continue
            detections.append(
                {
                    "origin": "package",
                    "file": path.name,
                    "obs_id": str(item.get("obs_id", "")),
                    "name": str(item.get("candidate_id", "")),
                    "time_utc": str(item.get("date_obs", "")),
                    "time": time,
                    "ra": float(item["ra_deg"]),
                    "dec": float(item["dec_deg"]),
                    "pos_err_arcsec": float(item["radius_arcsec"]),
                    "significance": item.get("significance"),
                }
            )
    return detections


def _time_gap_hours(left: datetime | None, right: datetime | None) -> float | None:
    if left is None or right is None:
        return None
    return abs((left - right).total_seconds()) / 3600.0


def _nearest_view(det: dict[str, Any], sep: float, gap: float | None) -> dict[str, Any]:
    return {
        "wxt_origin": det["origin"],
        "wxt_file": det["file"],
        "wxt_obs_id": det["obs_id"],
        "wxt_name": det["name"],
        "wxt_time_utc": det["time_utc"],
        "wxt_ra_deg": det["ra"],
        "wxt_dec_deg": det["dec"],
        "pos_err_arcsec": det["pos_err_arcsec"],
        "significance": det["significance"],
        "sep_arcsec": round(float(sep), 2),
        "q": round(float(sep) / det["pos_err_arcsec"], 4),
        "time_gap_hours": round(gap, 2) if gap is not None else None,
    }


def calibrate(
    anchors: list[dict[str, Any]],
    detections: list[dict[str, Any]],
    search_radius_factor: float,
    max_time_gap_hours: float,
) -> dict[str, Any]:
    per_anchor: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    for anchor in anchors:
        entry: dict[str, Any] = {
            "obs_id": anchor["obs_id"],
            "target_name": anchor["target_name"],
            "fxt_name": anchor["name"],
            "fxt_time_utc": anchor["time_utc"],
            "fxt_ra_deg": anchor["ra"],
            "fxt_dec_deg": anchor["dec"],
            "nearest_any": None,
            "nearest_within_time": None,
            "match": None,
            "n_candidates_in_constraints": 0,
        }
        if not detections:
            per_anchor.append(entry)
            continue
        seps = _grid_sep(
            np.array([[anchor["ra"], anchor["dec"]]]),
            np.array([[d["ra"], d["dec"]] for d in detections]),
        )[0] * 3600.0
        gaps = [_time_gap_hours(anchor["time"], d["time"]) for d in detections]
        numeric_gaps = [math.inf if gap is None else gap for gap in gaps]

        idx = int(np.argmin(seps))
        entry["nearest_any"] = _nearest_view(detections[idx], float(seps[idx]), gaps[idx])
        within_time = [i for i in range(len(detections)) if numeric_gaps[i] <= max_time_gap_hours]
        if within_time:
            idx_recent = min(within_time, key=lambda i: float(seps[i]))
            entry["nearest_within_time"] = _nearest_view(
                detections[idx_recent], float(seps[idx_recent]), gaps[idx_recent]
            )

        valid = [
            i
            for i in within_time
            if seps[i] <= search_radius_factor * detections[i]["pos_err_arcsec"]
        ]
        entry["n_candidates_in_constraints"] = len(valid)
        if not valid:
            per_anchor.append(entry)
            continue
        best = min(valid, key=lambda i: float(seps[i]))
        det = detections[best]
        gap = numeric_gaps[best]
        entry["match"] = _nearest_view(det, float(seps[best]), gap)
        pair = {
            "obs_id": anchor["obs_id"],
            "target_name": anchor["target_name"],
            "fxt_name": anchor["name"],
            "fxt_ra_deg": anchor["ra"],
            "fxt_dec_deg": anchor["dec"],
            "fxt_time_utc": anchor["time_utc"],
            "wxt_origin": det["origin"],
            "wxt_obs_id": det["obs_id"],
            "wxt_name": det["name"],
            "wxt_time_utc": det["time_utc"],
            "wxt_ra_deg": det["ra"],
            "wxt_dec_deg": det["dec"],
            "pos_err_arcsec": det["pos_err_arcsec"],
            "sep_arcsec": round(float(seps[best]), 2),
            "q": round(float(seps[best]) / det["pos_err_arcsec"], 4),
            "contained_90": bool(seps[best] <= det["pos_err_arcsec"]),
            "time_gap_hours": round(gap, 2),
        }
        pairs.append(pair)
        per_anchor.append(entry)

    qs = [pair["q"] for pair in pairs]
    stats: dict[str, Any] | None = None
    if qs:
        arr = np.array(qs, dtype=float)
        stats = {
            "n_pairs": len(pairs),
            "containment_within_pos_err": round(float(np.mean(arr <= 1.0)), 4),
            "q_median": round(float(np.median(arr)), 4),
            "q90": round(float(np.percentile(arr, 90)), 4),
            "q_max": round(float(arr.max()), 4),
            "sigma_eff_over_pos_err_from_median": round(float(np.median(arr) / 1.1774), 4),
        }
    return {
        "status": "computed" if pairs else "not_computable_no_overlapping_wxt_detection",
        "per_anchor": per_anchor,
        "pairs": pairs,
        "stats": stats,
    }


def build_report(
    fxt_rows: list[dict[str, Any]],
    anchors: list[dict[str, Any]],
    selected_obs_ids: list[str] | None,
    wxt_table_files: list[Path],
    table_detections: list[dict[str, Any]],
    package_files: list[Path],
    package_detections: list[dict[str, Any]],
    calibration: dict[str, Any],
    search_radius_factor: float,
    max_time_gap_hours: float,
) -> dict[str, Any]:
    table_times = sorted(d["time"] for d in table_detections)
    package_times = sorted(d["time"] for d in package_detections)
    all_detections = table_detections + package_detections
    wxt_times = sorted(d["time"] for d in all_detections)
    return {
        "demo": "wxt-error-calibration",
        "synthetic": False,
        "parameters": {
            "search_radius_factor": search_radius_factor,
            "max_time_gap_hours": max_time_gap_hours,
            "anchor": "highest-SNR FXTA source per selected FXT observation",
            "matching": "nearest angular separation among WXT detections satisfying radius and time-gap constraints",
            "pos_err_convention": "WXT table pos_err in arcmin x 60; WXT package POS_ERR in degrees x 3600; both 90% radius",
            "expected_if_90pct_radius": EXPECTED_IF_90PCT,
        },
        "inputs": {
            "fxt_source_file": None,
            "fxt_rows": len(fxt_rows),
            "fxt_obs": len({row["obs_id"] for row in fxt_rows}),
            "fxt_rows_time_min": min((row["time"] for row in fxt_rows if row["time"]), default=None),
            "fxt_rows_time_max": max((row["time"] for row in fxt_rows if row["time"]), default=None),
            "selected_obs_ids": list(selected_obs_ids) if selected_obs_ids else sorted({a["obs_id"] for a in anchors}),
            "wxt_table_files": [path.name for path in wxt_table_files],
            "wxt_table_rows": len(table_detections),
            "wxt_table_obs": len({d["obs_id"] for d in table_detections}),
            "wxt_table_time_min": table_times[0].strftime("%Y-%m-%d %H:%M:%S") if table_times else None,
            "wxt_table_time_max": table_times[-1].strftime("%Y-%m-%d %H:%M:%S") if table_times else None,
            "wxt_table_pos_err_arcsec_range": (
                [min(d["pos_err_arcsec"] for d in table_detections), max(d["pos_err_arcsec"] for d in table_detections)]
                if table_detections
                else None
            ),
            "wxt_package_files": [path.name for path in package_files],
            "wxt_package_detections": len(package_detections),
            "wxt_package_time_min": package_times[0].strftime("%Y-%m-%d %H:%M:%S") if package_times else None,
            "wxt_package_time_max": package_times[-1].strftime("%Y-%m-%d %H:%M:%S") if package_times else None,
            "wxt_rows_total": len(all_detections),
            "wxt_time_min": wxt_times[0].strftime("%Y-%m-%d %H:%M:%S") if wxt_times else None,
            "wxt_time_max": wxt_times[-1].strftime("%Y-%m-%d %H:%M:%S") if wxt_times else None,
        },
        "anchors": [
            {key: value for key, value in anchor.items() if key != "time"} for anchor in anchors
        ],
        "calibration": calibration,
        "outputs": {
            "pairs_csv": "wxt_error_calibration_pairs.csv",
        },
        "notes": [
            "This is NOT a calibration result unless calibration.status == 'computed'.",
            "FXT RA Err / Dec Err are per-axis values in arcsec with no stated confidence level; they are <= 4 arcsec and negligible against WXT pos_err of ~110-215 arcsec, so no error convolution is applied.",
            "Only the three FXT observations present in the FXT source-list export are anchored; 06800001998 is not in the export (rows end at 2026-12-21T23:34:59Z).",
            "If pos_err is a circular 90% radius, matched pairs should give containment ~0.90, median q ~0.548 and q90 ~1.0; q90 itself is the empirical scale factor to apply to pos_err.",
            "A time gap bound is applied because a WXT detection in another epoch is only usable for a persistent source; EP261221a is a transient trigger and needs near-simultaneous WXT data.",
        ],
    }


def _fmt_num(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "-"
    return f"{value:.{digits}f}"


def write_markdown(report: dict[str, Any], path: Path) -> None:
    inputs = report["inputs"]
    params = report["parameters"]
    calibration = report["calibration"]
    stats = calibration["stats"]
    pairs = calibration["pairs"]

    lines: list[str] = []
    lines.append("# WXT 位置误差标定（FXT 主源锚定，v0）")
    lines.append("")
    lines.append("- 入口：`examples/wxt_error_calibration.py`；只读读取 FXT 官方源表、WXT 源表导出与 WXT 单源包")
    lines.append(
        f"- FXT 官方源表：{inputs['fxt_rows']} 行、{inputs['fxt_obs']} 个 obs（{inputs['fxt_rows_time_min']} 至 {inputs['fxt_rows_time_max']} UTC）；锚点 {len(report['anchors'])} 个，取每个 obs 的 FXTA 最高 SNR 源"
    )
    lines.append(
        f"- 现成 WXT 数据：源表 {inputs['wxt_table_rows']} 条检测 / {inputs['wxt_table_obs']} 个 obs（{inputs['wxt_table_time_min']} 至 {inputs['wxt_table_time_max']} UTC）；WXT 单源包 {inputs['wxt_package_detections']} 条检测（{inputs['wxt_package_time_min']} 至 {inputs['wxt_package_time_max']} UTC）"
    )
    lines.append(
        f"- 匹配约束：`θ ≤ {params['search_radius_factor']:g} × pos_err` 且 `|Δt| ≤ {params['max_time_gap_hours']:g} h`，取夹角最小者；`pos_err` 按已确认口径为 90% 包含半径（源表角分 ×60，单源包度 ×3600）"
    )
    lines.append("")
    lines.append(
        f"**本次结论：匹配 {len(pairs)} 对，标定状态 `{calibration['status']}`。**"
        + (
            ""
            if stats
            else f"现有 WXT 数据没有任何检测落在 {len(report['anchors'])} 个选定 FXT 锚点的同期天区内，无法给出包含率、q90 或尺度因子；本版不产生任何标定数值。"
        )
    )
    lines.append("")
    lines.append(
        "- 选定 obs_id：" + "、".join(inputs["selected_obs_ids"]) + "（其余 FXT 源表 obs 不参与）"
    )
    lines.append("")
    lines.append("## 1. FXT 主源锚点")
    lines.append("")
    lines.append("| obs_id | 目标 | FXTA 主源 | RA (°) | Dec (°) | RA/Dec 误差（″） | SNR | FXTB 最高 SNR 源与 FXTA 夹角（″） | 观测时刻（UTC） |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for anchor in report["anchors"]:
        lines.append(
            f"| {anchor['obs_id']} | {anchor['target_name']} | {anchor['name']} | {anchor['ra']:.4f} | {anchor['dec']:.4f} | {_fmt_num(anchor['ra_err'], 1)}/{_fmt_num(anchor['dec_err'], 1)} | {_fmt_num(anchor['snr'], 1)} | {_fmt_num(anchor['ab_sep_arcsec'], 2)} | {anchor['time_utc']} |"
        )
    lines.append("")
    lines.append(
        "FXTA/FXTB 夹角是同一观测内两个探测器的最高 SNR 源之间的夹角，用来佐证锚点位置重复性；FXT 误差（≤4″）相对 WXT `pos_err`（约 110–215″）可忽略，未做误差卷积。"
    )
    lines.append("")
    lines.append("## 2. 锚点与现有 WXT 检测的距离")
    lines.append("")
    lines.append("| obs_id | 目标 | 最近 WXT 检测夹角（″） | 该源 pos_err（″） | 该源观测时刻（UTC） | 时间差（h） | 来源 | 时间约束内最近夹角（″） | 满足两项约束的候选数 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for item in calibration["per_anchor"]:
        near = item["nearest_any"]
        in_time = item["nearest_within_time"]
        near_sep = _fmt_num(near["sep_arcsec"], 1) if near else "-"
        near_err = _fmt_num(near["pos_err_arcsec"], 1) if near else "-"
        near_time = near["wxt_time_utc"] if near else "-"
        near_gap = _fmt_num(near["time_gap_hours"], 1) if near and near["time_gap_hours"] is not None else "-"
        near_src = f"{near['wxt_origin']}（{near['wxt_obs_id']} / {near['wxt_name']}）" if near else "-"
        in_time_sep = _fmt_num(in_time["sep_arcsec"], 1) if in_time else "-"
        lines.append(
            f"| {item['obs_id']} | {item['target_name']} | {near_sep} | {near_err} | {near_time} | {near_gap} | {near_src} | {in_time_sep} | {item['n_candidates_in_constraints']} |"
        )
    lines.append("")
    lines.append("## 3. 标定统计")
    lines.append("")
    if stats:
        lines.append("| n_pairs | 落在 pos_err 内比例 | 中位 q | q90 | q max | 中位 q 反推 σ_eff / pos_err |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        lines.append(
            f"| {stats['n_pairs']} | {stats['containment_within_pos_err']:.4f} | {stats['q_median']:.4f} | {stats['q90']:.4f} | {stats['q_max']:.4f} | {stats['sigma_eff_over_pos_err_from_median']:.4f} |"
        )
        lines.append("")
        lines.append(
            "若 `pos_err` 是圆对称 90% 半径，期望为：包含比例 0.90、中位 q≈0.548、q90≈1.00。`q90` 即把 `pos_err` 修到 90% 包含所需乘的尺度因子。"
        )
        lines.append("")
        lines.append("| obs_id | 目标 | FXT 源 | WXT 源 | 来源 | WXT obs_id | WXT 时刻（UTC） | pos_err（″） | θ（″） | q | q≤1 | Δt（h） |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for row in pairs:
            lines.append(
                f"| {row['obs_id']} | {row['target_name']} | {row['fxt_name']} | {row['wxt_name']} | {row['wxt_origin']} | {row['wxt_obs_id']} | {row['wxt_time_utc']} | {row['pos_err_arcsec']:.1f} | {row['sep_arcsec']:.2f} | {row['q']:.4f} | {row['contained_90']} | {row['time_gap_hours']:.1f} |"
            )
    else:
        lines.append("无法计算：本次运行的匹配对为 0。")
        lines.append("")
        nearest_items = [item for item in calibration["per_anchor"] if item["nearest_any"]]
        nearest_text = "、".join(
            f"{item['obs_id']} {_fmt_num(item['nearest_any']['sep_arcsec'], 1)}″" for item in nearest_items
        )
        lines.append(
            f"- {len(calibration['per_anchor'])} 个 FXT 锚点到最近 WXT 检测的夹角为：{nearest_text or '-'}，远大于任何 `pos_err`（约 110–215″），且时间差为数天至数周。"
        )
        lines.append("- 也就是说，现有 WXT 素材（时间范围见上）与这些 FXT 观测既不同期也不同天区；锚点位置无法与任何 WXT 检测配对。")
        lines.append("- 本报告不给包含率、q90、尺度因子或任何默认值；`synthetic=false`，零样本不构成标定。")
    lines.append("")
    lines.append("## 4. 要完成标定需要的数据")
    lines.append("")
    anchor_times = [_parse_time(anchor["time_utc"]) for anchor in report["anchors"]]
    anchor_times = [t for t in anchor_times if t is not None]
    if anchor_times:
        bj_start = min(anchor_times) + timedelta(hours=8)
        bj_end = max(anchor_times) + timedelta(hours=8)
        date_hint = f"北京时间 {bj_start:%Y-%m-%d} 至 {bj_end:%Y-%m-%d}"
    else:
        date_hint = "覆盖锚点观测时刻的日期"
    lines.append(
        f"- 一份覆盖 **{date_hint}** 的 **WXT 源表导出 CSV**（45 列，`wxt_so_*.csv` 或 WXT source list 导出；不是 FXT 源表）。文件放进 `ep date/` 后运行："
    )
    lines.append("")
    lines.append("```bash")
    lines.append(
        ".venv/Scripts/python.exe examples/wxt_error_calibration.py --fxt-src \"../ep date/fxt_src_list.csv\" --wxt-table \"../ep date/<wxt_src_list>.csv\" "
        + " ".join(f"--obs-id {obs}" for obs in inputs["selected_obs_ids"])
    )
    lines.append("```")
    lines.append("")
    lines.append(
        "- 下载后自查：CSV 为 45 列；搜得到 " + "、".join(f"`{obs}`" for obs in inputs["selected_obs_ids"]) + "（`06800001998` 不在当前 FXT 源表内）。"
    )
    lines.append("- 若源表仍缺这些 obs，则需要对应 obs 的 WXT 单源包（含目标所在 CMOS 模块）；单源包同样可经 `--wxt-package-dir` 纳入。")
    lines.append("")
    lines.append("## 5. 限制")
    lines.append("")
    for note in report["notes"]:
        lines.append(f"- {note}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _locate_packages(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    files: list[Path] = []
    for pattern in ("ep*wxtCMOS*.zip", "*wxt*.zip"):
        files.extend(directory.glob(pattern))
    return sorted({path.resolve() for path in files})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fxt-src", type=Path, required=True, help="Official FXT source-list CSV (read-only).")
    parser.add_argument(
        "--wxt-table",
        type=Path,
        action="append",
        default=None,
        help="WXT source-table CSV export (pos_err in arcmin); may be repeated. Defaults to the bundled November export if present.",
    )
    parser.add_argument(
        "--wxt-package-dir",
        type=Path,
        action="append",
        default=None,
        help="Directory with WXT single-source packages; defaults to ../ep date if it exists.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--obs-id",
        action="append",
        default=None,
        help="FXT obs_id to anchor on; may be repeated. Defaults to every obs in the FXT source table.",
    )
    parser.add_argument("--search-radius-factor", type=float, default=3.0)
    parser.add_argument("--max-time-gap-hours", type=float, default=24.0)
    args = parser.parse_args()

    table_files = list(args.wxt_table or [])
    if not table_files and DEFAULT_WXT_TABLE.is_file():
        table_files = [DEFAULT_WXT_TABLE]
    table_detections: list[dict[str, Any]] = []
    for path in table_files:
        if not path.is_file():
            raise SystemExit(f"WXT source table not found: {path}")
        table_detections.extend(read_wxt_table(path))
    package_dirs = list(args.wxt_package_dir or [])
    if not package_dirs and DEFAULT_WXT_PACKAGE_DIR.is_dir():
        package_dirs = [DEFAULT_WXT_PACKAGE_DIR]
    package_files: list[Path] = []
    for directory in package_dirs:
        package_files.extend(_locate_packages(directory))
    package_files = sorted({path.resolve() for path in package_files})
    package_detections = read_wxt_packages(package_files)

    fxt_rows = read_fxt_rows(args.fxt_src)
    selected_obs = list(args.obs_id) if args.obs_id else None
    anchors = select_anchors(fxt_rows, selected_obs)
    if not anchors:
        raise SystemExit("no FXT anchor found for the selected obs_id values")
    calibration = calibrate(anchors, table_detections + package_detections, args.search_radius_factor, args.max_time_gap_hours)
    report = build_report(
        fxt_rows,
        anchors,
        selected_obs,
        table_files,
        table_detections,
        package_files,
        package_detections,
        calibration,
        args.search_radius_factor,
        args.max_time_gap_hours,
    )
    report["inputs"]["fxt_source_file"] = args.fxt_src.name

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "wxt_error_calibration_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_markdown(report, args.output_dir / "wxt_error_calibration_report.md")
    with (args.output_dir / "wxt_error_calibration_pairs.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(PAIR_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(calibration["pairs"])
    stats = calibration["stats"]
    print(
        f"anchors={len(anchors)} wxt_detections={len(table_detections) + len(package_detections)} "
        f"pairs={len(calibration['pairs'])} status={calibration['status']} "
        f"q90={stats['q90'] if stats else 'n/a'}"
    )


if __name__ == "__main__":
    main()
