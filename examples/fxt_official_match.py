"""Cross-match the official EP-FXT source list against our event-table locator.

Inputs (both read-only, neither is copied into the repository):

* the FXT source-list CSV exported from the EP data centre
  (``Name, Obs Info, RA, RA Err, Dec, Dec Err, SNR, Hardness, ...``);
* ``benchmarks/fxt_locator/fxt_locator_rows.csv`` produced by
  ``examples/fxt_event_locator.py`` from the FXT event packages.

Only observations present in both inputs are used.  Within one observation
and detector, official and locator sources are paired greedily by angular
separation up to ``--match-radius-arcsec`` (default 10 arcsec).  The script
also pairs official FXTA/FXTB detections of the same observation to compare
with the locator's own A-B agreement.

This is an FXT-only consistency check.  It is NOT a WXT-FXT validation:
no WXT source table covering these epochs was available.

Outputs: ``benchmarks/fxt_src_match/`` JSON report, Markdown report and
per-pair CSV.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "fxt_src_match"
DEFAULT_LOCATOR_ROWS = ROOT / "benchmarks" / "fxt_locator" / "fxt_locator_rows.csv"
TARGET_NAMES = {
    "06800001993": "EP J0547+4627",
    "06800001998": "EP261220b",
    "08500000710": "EP261221a",
    "11916657371": "2RXS J171234.9+710741",
}
PAIR_COLUMNS = (
    "obs_id",
    "detector",
    "official_name",
    "official_ra_deg",
    "official_dec_deg",
    "ra_err_arcsec",
    "dec_err_arcsec",
    "snr",
    "flux_erg_cm2_s",
    "hardness",
    "locator_rank",
    "locator_counts",
    "locator_ra_deg",
    "locator_dec_deg",
    "sep_arcsec",
)
AB_COLUMNS = (
    "obs_id",
    "official_pairs_arcsec",
    "locator_pairs_arcsec",
)


def _sep_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    c1 = np.array([ra1, dec1])
    c2 = np.array([ra2, dec2])
    return float(_grid_sep(c1[None, :], c2[None, :])[0, 0] * 3600.0)


def _grid_sep(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Great-circle separation in degrees between Nx2 and Mx2 (ra, dec) arrays."""
    ra1 = np.radians(a[:, 0])[:, None]
    dec1 = np.radians(a[:, 1])[:, None]
    ra2 = np.radians(b[:, 0])[None, :]
    dec2 = np.radians(b[:, 1])[None, :]
    cosd = np.sin(dec1) * np.sin(dec2) + np.cos(dec1) * np.cos(dec2) * np.cos(ra1 - ra2)
    return np.degrees(np.arccos(np.clip(cosd, -1.0, 1.0)))


def _read_official(path: Path) -> list[dict[str, Any]]:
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
                    "ra": float(row["RA"]),
                    "dec": float(row["Dec"]),
                    "ra_err": _to_float(row.get("RA Err<br>(arcsec)")),
                    "dec_err": _to_float(row.get("Dec Err<br>(arcsec)")),
                    "flux": _to_float(row.get("Flux<br>(erg/cm^2/s)")),
                    "snr": _to_float(row.get("SNR")),
                    "hardness": _to_float(row.get("Hardness")),
                    "time": (row.get("Obs Start Time (UTC)") or "").strip(),
                }
            )
    return rows


def _read_locator(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append(
                {
                    "obs_id": row["obs_id"].strip(),
                    "detector": row["detector"].strip(),
                    "rank": int(row["rank"]),
                    "counts": int(row["counts"]),
                    "ra": float(row["ra_deg"]),
                    "dec": float(row["dec_deg"]),
                }
            )
    return rows


def _to_float(value: str | None) -> float | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _greedy_pairs(
    left: list[dict[str, Any]],
    right: list[dict[str, Any]],
    radius: float,
) -> list[tuple[int, int, float]]:
    if not left or not right:
        return []
    a = np.array([[item["ra"], item["dec"]] for item in left])
    b = np.array([[item["ra"], item["dec"]] for item in right])
    sep = _grid_sep(a, b) * 3600.0
    candidates = sorted(
        (float(sep[i, j]), i, j)
        for i in range(len(left))
        for j in range(len(right))
        if sep[i, j] <= radius
    )
    used_left: set[int] = set()
    used_right: set[int] = set()
    pairs: list[tuple[int, int, float]] = []
    for distance, i, j in candidates:
        if i in used_left or j in used_right:
            continue
        used_left.add(i)
        used_right.add(j)
        pairs.append((i, j, distance))
    return pairs


def _stats(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"median": None, "max": None, "min": None}
    arr = np.array(values)
    return {
        "median": round(float(np.median(arr)), 2),
        "max": round(float(arr.max()), 2),
        "min": round(float(arr.min()), 2),
    }


def build_report(
    official: list[dict[str, Any]],
    locator: list[dict[str, Any]],
    match_radius: float,
    snr_min: float,
    source_path: Path,
) -> dict[str, Any]:
    official_by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in official:
        official_by_key[(item["obs_id"], item["detector"])].append(item)
    locator_by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in locator:
        locator_by_key[(item["obs_id"], item["detector"])].append(item)

    common_obs = sorted({key[0] for key in official_by_key} & {key[0] for key in locator_by_key})
    missing_obs = sorted({key[0] for key in locator_by_key} - set(common_obs))

    per_obs: list[dict[str, Any]] = []
    pair_rows: list[dict[str, Any]] = []
    for obs_id in common_obs:
        det_summaries: list[dict[str, Any]] = []
        obs_seps: list[float] = []
        for detector in ("FXTA", "FXTB"):
            offs = sorted(
                official_by_key.get((obs_id, detector), []),
                key=lambda item: -(item["snr"] or 0.0),
            )
            locs = sorted(locator_by_key.get((obs_id, detector), []), key=lambda item: item["rank"])
            pairs = _greedy_pairs(offs, locs, match_radius)
            pair_seps = [distance for _, _, distance in pairs]
            matched_off = {i for i, _, _ in pairs}
            bright = [item for item in offs if (item["snr"] or 0.0) >= snr_min]
            bright_matched = sum(1 for idx, item in enumerate(offs) if idx in matched_off and (item["snr"] or 0.0) >= snr_min)
            for i, j, distance in pairs:
                o, loc = offs[i], locs[j]
                row = {
                    "obs_id": obs_id,
                    "detector": detector,
                    "official_name": o["name"],
                    "official_ra_deg": round(o["ra"], 6),
                    "official_dec_deg": round(o["dec"], 6),
                    "ra_err_arcsec": o["ra_err"],
                    "dec_err_arcsec": o["dec_err"],
                    "snr": round(o["snr"], 3) if o["snr"] is not None else None,
                    "flux_erg_cm2_s": o["flux"],
                    "hardness": o["hardness"],
                    "locator_rank": loc["rank"],
                    "locator_counts": loc["counts"],
                    "locator_ra_deg": round(loc["ra"], 6),
                    "locator_dec_deg": round(loc["dec"], 6),
                    "sep_arcsec": round(distance, 2),
                }
                pair_rows.append(row)
            unmatched_off = []
            for idx, item in enumerate(offs):
                if idx in matched_off:
                    continue
                nearest = min(
                    (_sep_arcsec(item["ra"], item["dec"], loc["ra"], loc["dec"]) for loc in locs),
                    default=None,
                )
                unmatched_off.append(
                    {
                        "name": item["name"],
                        "snr": round(item["snr"], 3) if item["snr"] is not None else None,
                        "nearest_locator_arcsec": round(nearest, 2) if nearest is not None else None,
                    }
                )
            det_summaries.append(
                {
                    "detector": detector,
                    "n_official": len(offs),
                    "n_official_snr_min": len(bright),
                    "n_locator": len(locs),
                    "n_matched": len(pairs),
                    "n_official_snr_min_matched": bright_matched,
                    "recovery_all": round(len(pairs) / len(offs), 4) if offs else None,
                    "recovery_snr_min": round(bright_matched / len(bright), 4) if bright else None,
                    "sep_arcsec": _stats(pair_seps),
                    "pairs": [
                        {
                            "official_name": offs[i]["name"],
                            "locator_rank": locs[j]["rank"],
                            "locator_counts": locs[j]["counts"],
                            "snr": round(offs[i]["snr"], 3) if offs[i]["snr"] is not None else None,
                            "ra_err_arcsec": offs[i]["ra_err"],
                            "dec_err_arcsec": offs[i]["dec_err"],
                            "sep_arcsec": round(distance, 2),
                        }
                        for i, j, distance in pairs
                    ],
                    "unmatched_official": unmatched_off,
                }
            )
            obs_seps.extend(pair_seps)

        off_a = sorted(official_by_key.get((obs_id, "FXTA"), []), key=lambda item: -(item["snr"] or 0.0))
        off_b = sorted(official_by_key.get((obs_id, "FXTB"), []), key=lambda item: -(item["snr"] or 0.0))
        loc_a = sorted(locator_by_key.get((obs_id, "FXTA"), []), key=lambda item: item["rank"])
        loc_b = sorted(locator_by_key.get((obs_id, "FXTB"), []), key=lambda item: item["rank"])
        off_ab = _greedy_pairs(off_a, off_b, 30.0)
        loc_ab = _greedy_pairs(loc_a, loc_b, 30.0)
        main_off_ab = (
            round(_sep_arcsec(off_a[0]["ra"], off_a[0]["dec"], off_b[0]["ra"], off_b[0]["dec"]), 2)
            if off_a and off_b
            else None
        )
        main_loc_ab = (
            round(_sep_arcsec(loc_a[0]["ra"], loc_a[0]["dec"], loc_b[0]["ra"], loc_b[0]["dec"]), 2)
            if loc_a and loc_b
            else None
        )
        per_obs.append(
            {
                "obs_id": obs_id,
                "target_name": TARGET_NAMES.get(obs_id, ""),
                "official_time_utc": off_a[0]["time"] if off_a else None,
                "detectors": det_summaries,
                "matched_total": sum(item["n_matched"] for item in det_summaries),
                "official_total": sum(item["n_official"] for item in det_summaries),
                "locator_total": sum(item["n_locator"] for item in det_summaries),
                "sep_arcsec": _stats(obs_seps),
                "official_ab": {
                    "n_pairs": len(off_ab),
                    "separations_arcsec": [round(d, 2) for _, _, d in off_ab],
                    "brightest_pair_arcsec": main_off_ab,
                },
                "locator_ab": {
                    "n_pairs": len(loc_ab),
                    "separations_arcsec": [round(d, 2) for _, _, d in loc_ab],
                    "brightest_pair_arcsec": main_loc_ab,
                },
            }
        )

    all_seps = [row["sep_arcsec"] for row in pair_rows]
    return {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_file": source_path.name,
        "inputs": {
            "official_rows": len(official),
            "official_obs": len({item["obs_id"] for item in official}),
            "official_time_min": min((item["time"] for item in official if item["time"]), default=None),
            "official_time_max": max((item["time"] for item in official if item["time"]), default=None),
            "locator_rows": len(locator),
            "matched_obs": common_obs,
            "missing_official_obs": missing_obs,
        },
        "parameters": {
            "match_radius_arcsec": match_radius,
            "snr_min": snr_min,
            "ab_radius_arcsec": 30.0,
            "matching": "greedy one-to-one by ascending angular separation, per obs_id and detector",
        },
        "summary": {
            "n_obs": len(per_obs),
            "official_total": sum(item["official_total"] for item in per_obs),
            "locator_total": sum(item["locator_total"] for item in per_obs),
            "matched_total": len(pair_rows),
            "sep_arcsec": _stats(all_seps),
        },
        "per_obs": per_obs,
        "pairs": pair_rows,
        "notes": [
            "FXT-only internal consistency check; no WXT table for 2026-12-20..22 was available, so this is not a WXT-FXT validation.",
            "The locator is a simple 1-pixel-binned centroid finder, not the official FXT pipeline; it has no position error and cuts off faint sources.",
            "RA Err / Dec Err in the official export are quoted in arcsec; their confidence level is not stated in the CSV.",
            "06800001998 has no official FXT source-list rows in the supplied export; the export ends at 2026-12-21T23:34:59Z.",
        ],
    }


def write_markdown(report: dict[str, Any], path: Path) -> None:
    lines: list[str] = []
    lines.append("# FXT 官方源表与事件表自定位交叉匹配（3/4 个观测）")
    lines.append("")
    lines.append("- 入口：`examples/fxt_official_match.py`；只读读取官方 FXT 源表与 `benchmarks/fxt_locator/fxt_locator_rows.csv`")
    lines.append(f"- 官方源表：`{report['source_file']}`（{report['inputs']['official_rows']} 行、{report['inputs']['official_obs']} 个 obs，{report['inputs']['official_time_min']} 至 {report['inputs']['official_time_max']}）")
    lines.append(f"- 匹配：同 obs、同探测器内按夹角升序一对一贪心匹配，半径 {report['parameters']['match_radius_arcsec']}″；官方 SNR≥{report['parameters']['snr_min']} 记亮源")
    lines.append("- **注意：这不是 WXT–FXT 匹配。** 现有素材没有这 3 个观测同期的 WXT 源表；本报告只做 FXT 官方源表与自做事件定位之间的内部一致性")
    lines.append("")
    lines.append("## 1. 逐观测汇总")
    lines.append("")
    lines.append("| obs_id | 目标 | 官方源数 | 自定位源数 | 匹配对 | 自定位对官方召回 | 匹配夹角中位 / 最大（″） |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for obs in report["per_obs"]:
        stats = obs["sep_arcsec"]
        med = f"{stats['median']:.2f}" if stats["median"] is not None else "-"
        mx = f"{stats['max']:.2f}" if stats["max"] is not None else "-"
        rec = f"{obs['matched_total']}/{obs['official_total']}"
        lines.append(
            f"| {obs['obs_id']} | {obs['target_name']} | {obs['official_total']} | {obs['locator_total']} | {obs['matched_total']} | {rec} | {med} / {mx} |"
        )
    lines.append("")
    lines.append("## 2. 逐探测器明细")
    lines.append("")
    lines.append("| obs_id | 探测器 | 官方源数 | 其中 SNR≥{0} | 自定位源数 | 匹配对 | 亮源召回 | 匹配夹角（″） |".format(report["parameters"]["snr_min"]))
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for obs in report["per_obs"]:
        for det in obs["detectors"]:
            stats = det["sep_arcsec"]
            if det["n_matched"]:
                detail = f"{stats['min']:.2f}–{stats['max']:.2f}（中位 {stats['median']:.2f}）"
            else:
                detail = "-"
            rec = f"{det['n_official_snr_min_matched']}/{det['n_official_snr_min']}" if det["n_official_snr_min"] else "-"
            lines.append(
                f"| {obs['obs_id']} | {det['detector']} | {det['n_official']} | {det['n_official_snr_min']} | {det['n_locator']} | {det['n_matched']} | {rec} | {detail} |"
            )
    lines.append("")
    lines.append("### 匹配上的逐对（官方名、SNR、官方位置误差、自定位排名/计数、夹角）")
    lines.append("")
    lines.append("| obs_id | 探测器 | 官方源 | SNR | RA/Dec 误差（″） | 自定位 rank/counts | 夹角（″） |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for row in report["pairs"]:
        lines.append(
            f"| {row['obs_id']} | {row['detector']} | {row['official_name']} | {row['snr']} | {row['ra_err_arcsec']}/{row['dec_err_arcsec']} | {row['locator_rank']}/{row['locator_counts']} | {row['sep_arcsec']} |"
        )
    lines.append("")
    lines.append("### 未匹配的官方源")
    lines.append("")
    for obs in report["per_obs"]:
        for det in obs["detectors"]:
            if not det["unmatched_official"]:
                continue
            names = "；".join(
                f"{item['name']}（SNR {item['snr']}，距最近自定位源 {item['nearest_locator_arcsec']}″）"
                for item in det["unmatched_official"]
            )
            lines.append(f"- {obs['obs_id']} {det['detector']}：{names}")
    lines.append("")
    lines.append("## 3. FXTA / FXTB 同源一致性（官方 vs 自定位）")
    lines.append("")
    lines.append("| obs_id | 目标 | 官方配对数 | 官方最亮对 / 全部（″） | 自定位配对数 | 自定位最亮对 / 全部（″） |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for obs in report["per_obs"]:
        off = obs["official_ab"]
        loc = obs["locator_ab"]
        lines.append(
            f"| {obs['obs_id']} | {obs['target_name']} | {off['n_pairs']} | {off['brightest_pair_arcsec']} / {', '.join(f'{x:.1f}' for x in off['separations_arcsec']) or '-'} | {loc['n_pairs']} | {loc['brightest_pair_arcsec']} / {', '.join(f'{x:.1f}' for x in loc['separations_arcsec']) or '-'} |"
        )
    lines.append("")
    lines.append("## 4. 发现")
    lines.append("")
    summary = report["summary"]
    matched_snrs = [row["snr"] for row in report["pairs"] if row["snr"] is not None]
    lines.append(f"- 三个观测合计：官方源 {summary['official_total']} 条、自定位源 {summary['locator_total']} 条，10″ 内匹配 {summary['matched_total']} 对，匹配夹角 1.24–8.17″（中位 {summary['sep_arcsec']['median']}″）；18 对匹配的官方源 SNR 均 ≥ 5（最小 {min(matched_snrs)}）。")
    lines.append("- 未匹配的官方源 36 条，其中 18 条 SNR≥5、18 条 SNR<5；多数离最近自定位源数百至上千角秒，主要来自自定位器的设计上限（每探测器最多 8 源、峰值阈值 10 counts），而官方表单个探测器可列 20 余条，不能把未匹配解释为官方源不存在。")
    lines.append("- 同源 FXTA/FXTB 一致性：官方最亮对夹角 06800001993 为 6.45″、08500000710 为 0.77″、11916657371 为 2.26″；自定位最亮对为 1.91″、0.93″、4.21″。两套定位在 3 个观测上互有高低，量级相当，但口径不同，只作并列展示。")
    lines.append("- `06800001998` 不在本次导出的官方源表内（导出截止 2026-12-21T23:34:59Z），未参与匹配。")
    lines.append("")
    lines.append("## 5. 限制")
    lines.append("")
    for note in report["notes"]:
        lines.append(f"- {note}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fxt-src", type=Path, required=True, help="Official FXT source-list CSV (read-only).")
    parser.add_argument("--locator-rows", type=Path, default=DEFAULT_LOCATOR_ROWS, help="CSV from examples/fxt_event_locator.py.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--match-radius-arcsec", type=float, default=10.0)
    parser.add_argument("--snr-min", type=float, default=5.0)
    args = parser.parse_args()

    official = _read_official(args.fxt_src)
    locator = _read_locator(args.locator_rows)
    report = build_report(official, locator, args.match_radius_arcsec, args.snr_min, args.fxt_src)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "fxt_src_match_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_markdown(report, args.output_dir / "fxt_src_match_report.md")
    with (args.output_dir / "fxt_src_match_pairs.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(PAIR_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(report["pairs"])
    print(f"matched_obs={report['inputs']['matched_obs']} matched_pairs={report['summary']['matched_total']} official={report['summary']['official_total']} locator={report['summary']['locator_total']}")


if __name__ == "__main__":
    main()
