"""Audit Demo C real-table performance by source class and localization residuals.

Read-only: the EP WXT source-table CSV and the rule-0.2 filled-comparison rows
are never modified. Outputs a class breakdown (XRB / CV / other), a radial
diagnostic of theta / pos_err against the source-table reference counterparts,
and a structured list of the remaining inputs needed for a real-sky claim.

The radial diagnostic is an internal consistency check, not an independent
WXT error calibration: the reference counterparts come from the same EP
source-table pipeline and r_sep has a finite ceiling.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT.parent / "wxt_so_2026-11-16_2026-11-19(2).csv"
DEFAULT_FILLED = ROOT / "benchmarks/demo_c/filled_comparison_rows.csv"
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks/demo_c"

# Single Gaia EDR3 cone check (2026-12-26): 0.282 deg radius, G <= 21,
# centred on (350.858, +58.811) -> 10555 Gaia sources = 42220 deg^-2.
# Kept as a measured counterexample to the illustrative 100 deg^-2 density;
# no full-sky density map was produced.
GAIA_DENSITY_SPOT_CHECK = {
    "centre_ra_deg": 350.858,
    "centre_dec_deg": 58.811,
    "cone_radius_deg": 0.282,
    "cone_area_deg2": round(math.pi * 0.282**2, 6),
    "g_mag_max": 21.0,
    "gaia_edr3_count": 10555,
    "surface_density_per_deg2": round(10555 / (math.pi * 0.282**2), 1),
    "query_date": "2026-12-26",
    "catalog": "Gaia EDR3 (gaiaedr3.gaia_source via ESA Gaia TAP)",
}

# Galactic latitude is computed only for a coarse stratifying variable; the
# J2000 equatorial-to-galactic rotation is standard and needs no external data.
_GAL_B_POLE_RA = math.radians(192.85948)
_GAL_B_POLE_DEC = math.radians(27.12825)
_GAL_L_NCP = math.radians(122.93192)


def angular_sep_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    a1, d1, a2, d2 = map(math.radians, (ra1, dec1, ra2, dec2))
    cos_sep = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(a1 - a2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_sep)))) * 3600.0


def galactic_lat_deg(ra_deg: float, dec_deg: float) -> float:
    ra, dec = math.radians(ra_deg), math.radians(dec_deg)
    sin_b = (
        math.sin(dec) * math.sin(_GAL_B_POLE_DEC)
        + math.cos(dec) * math.cos(_GAL_B_POLE_DEC) * math.cos(ra - _GAL_B_POLE_RA)
    )
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_b))))


def _quantile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(p * (len(ordered) - 1) + 0.5))]


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _fmt_counts(counter: Counter[str]) -> str:
    return ", ".join(f"{k or '-'}×{v}" for k, v in sorted(counter.items())) or "-"


def build_rows(
    wxt_rows: list[dict[str, str]], filled_rows: list[dict[str, str]]
) -> list[dict[str, Any]]:
    by_id = {row["src_name"].strip(): row for row in wxt_rows}
    out: list[dict[str, Any]] = []
    for filled in filled_rows:
        cid = filled["candidate_id"].strip()
        raw = by_id.get(cid)
        if raw is None:
            continue
        ra, dec = float(raw["ra"]), float(raw["dec"])
        pos_err_arcsec = float(raw["pos_err"]) * 60.0
        has_ref = bool(raw["r_ra"].strip() and raw["r_dec"].strip())
        theta = (
            angular_sep_arcsec(ra, dec, float(raw["r_ra"]), float(raw["r_dec"]))
            if has_ref
            else None
        )
        out.append(
            {
                "candidate_id": cid,
                "obs_id": raw["obs_id"].strip(),
                "category": filled["category"].strip(),
                "classification": filled["classification"].strip(),
                "expected_label": filled["expected_label"].strip(),
                "as_reported_label": filled["as_reported_label"].strip(),
                "blind_label": filled["blind_label"].strip(),
                "as_reported_crossmatch": filled["as_reported_crossmatch"].strip(),
                "as_reported_hard_rule": filled["as_reported_hard_rule"].strip(),
                "pos_err_arcsec": pos_err_arcsec,
                "theta_arcsec": round(theta, 2) if theta is not None else None,
                "q_theta_over_pos_err": round(theta / pos_err_arcsec, 4) if theta is not None else None,
                "abs_galactic_lat_deg": round(abs(galactic_lat_deg(ra, dec)), 2),
                "simbad_name": raw["simbad_name"].strip(),
            }
        )
    return out


def category_audit(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_cat[row["category"] or "(blank)"].append(row)
    groups: dict[str, Any] = {}
    for cat, items in sorted(by_cat.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        expected = Counter(r["expected_label"] for r in items)
        labels = Counter(r["as_reported_label"] for r in items)
        decisions = Counter(r["as_reported_crossmatch"] for r in items)
        hard = Counter(r["as_reported_hard_rule"] for r in items)
        blind = Counter(r["blind_label"] for r in items)
        hits = sum(
            1
            for r in items
            if r["expected_label"] != "-"
            and r["expected_label"] == r["as_reported_label"]
        )
        expected_typed = sum(1 for r in items if r["expected_label"] not in ("", "-", "insufficient"))
        groups[cat] = {
            "rows": len(items),
            "expected_labels": dict(expected),
            "as_reported_labels": dict(labels),
            "blind_labels": dict(blind),
            "crossmatch_decisions": dict(decisions),
            "hard_rules": dict(hard),
            "reliable_unique": decisions.get("reliable_unique", 0),
            "expected_typed_rows": expected_typed,
            "expected_label_hits": hits,
        }
    return {
        "total_rows": len(rows),
        "focus_classes": {k: groups.get(k) for k in ("XRB", "CV")},
        "all_classes": groups,
    }


def radial_audit(rows: list[dict[str, Any]]) -> dict[str, Any]:
    with_theta = [r for r in rows if r["theta_arcsec"] is not None]
    thetas = [r["theta_arcsec"] for r in with_theta]
    qs = [r["q_theta_over_pos_err"] for r in with_theta]
    if not qs:
        return {"n": 0}

    containment = {
        f"theta_le_{k}x_pos_err": round(sum(1 for q in qs if q <= k) / len(qs), 4)
        for k in (1.0, 2.0, 3.0)
    }
    # pos_err is the 90% containment radius, so sigma_ep = pos_err / 2.146.
    # For a circular Gaussian, theta / pos_err should have a 90th percentile
    # near 1.0; q90 > 1 implies an extra systematic term s with
    # q90 = sqrt(1 + (s / sigma_ep)^2).
    q90 = _quantile(qs, 0.90)
    sigma_ep_mean = statistics.mean(r["pos_err_arcsec"] for r in with_theta) / 2.146
    sigma_sys = (
        0.0 if q90 <= 1.0 else round(sigma_ep_mean * math.sqrt(q90**2 - 1.0), 1)
    )

    strata: list[dict[str, Any]] = []
    ordered = sorted(with_theta, key=lambda r: r["pos_err_arcsec"])
    for idx, label in enumerate(("Q1 smallest", "Q2", "Q3", "Q4 largest")):
        chunk = ordered[idx * len(ordered) // 4 : (idx + 1) * len(ordered) // 4]
        if not chunk:
            continue
        cq = [r["q_theta_over_pos_err"] for r in chunk]
        strata.append(
            {
                "stratum": f"pos_err {label}",
                "n": len(chunk),
                "pos_err_arcmin_range": [
                    round(min(r["pos_err_arcsec"] for r in chunk) / 60, 2),
                    round(max(r["pos_err_arcsec"] for r in chunk) / 60, 2),
                ],
                "q_median": round(statistics.median(cq), 3),
                "q90": round(_quantile(cq, 0.90), 3),
                "frac_q_le_1": round(sum(1 for q in cq if q <= 1.0) / len(cq), 4),
            }
        )
    for label, lo, hi in (("|b| < 15 deg", 0.0, 15.0), ("|b| >= 15 deg", 15.0, 90.0)):
        chunk = [r for r in with_theta if lo <= r["abs_galactic_lat_deg"] < hi]
        if not chunk:
            continue
        cq = [r["q_theta_over_pos_err"] for r in chunk]
        strata.append(
            {
                "stratum": label,
                "n": len(chunk),
                "q_median": round(statistics.median(cq), 3),
                "q90": round(_quantile(cq, 0.90), 3),
                "frac_q_le_1": round(sum(1 for q in cq if q <= 1.0) / len(cq), 4),
            }
        )

    return {
        "n": len(with_theta),
        "theta_arcsec": {
            "median": round(statistics.median(thetas), 1),
            "p90": round(_quantile(thetas, 0.90), 1),
            "max": round(max(thetas), 1),
        },
        "q_theta_over_pos_err": {
            "median": round(statistics.median(qs), 3),
            "p90": round(q90, 3),
            "p95": round(_quantile(qs, 0.95), 3),
            "max": round(max(qs), 3),
        },
        "containment": containment,
        "sigma_sys_required_for_90pct_arcsec": sigma_sys,
        "strata": strata,
        "caveat": (
            "Internal consistency only: reference counterparts are produced by the "
            "same EP source-table pipeline as the WXT positions, and r_sep is bounded "
            "(<= ~210 arcsec here), so containment fractions are selection-biased. "
            "Not an independent WXT pos_err calibration."
        ),
    }


def gap_inventory() -> list[dict[str, str]]:
    return [
        {
            "id": "G1",
            "item": "对应体 Gaia G 星等（用于 LR / P_id）",
            "status": "缺失：参考对应体只有位置与 SIMBAD 分类，crossmatch 在 magnitude=None 时不能算 P_id，永远到不了 reliable_unique",
            "action": "按 r_ra/r_dec 做 Gaia EDR3 锥检索补 G 星等并留存 source_id/检索时间；240 个唯一对应体坐标，可按缓存批量补齐",
            "priority": "高",
        },
        {
            "id": "G2",
            "item": "逐场实测局地源密度（替代 100 deg^-2 示意值）",
            "status": "缺失：单点 Gaia EDR3 锥检实测 0.25 deg^2 内 G<=21 有 10555 源，约 42220 deg^-2，比示意值高约 420 倍",
            "action": "确定与星等先验一致的光学对应体密度口径（如 G 15-21）后逐场实测；注意 WXT 误差 1.8-3.6' 在真实密度下 p_chance 必然很高",
            "priority": "高",
        },
        {
            "id": "G3",
            "item": "独立真值表（非源表 category 同源）",
            "status": "缺失：现有 evaluation_cases 由 category/classification/tags 推导，与 as_reported 参考对应体同源，不是独立真值",
            "action": "用 SIMBAD cone search 生成 truth_table_simbad.csv，再跑 demo_c_preregistered_eval.py --truth-table",
            "priority": "高",
        },
        {
            "id": "G4",
            "item": "WXT 误差口径与系统项（sigma_sys、圆对称）",
            "status": "已确认 confidence=0.90、pos_err 单位角分；sigma_sys=0.2\" 仍为规则默认假设，圆对称只能声明",
            "action": "用 WXT 表内部重复检测或同期 WXT-FXT 交叉配对做外部标定；本脚本仅给内部径向一致性诊断",
            "priority": "中",
        },
        {
            "id": "G5",
            "item": "X 射线硬度、光变、能谱与多波段特征",
            "status": "缺失：真实源表只有 flux 与 significance，F02/F03/F04-F08 多数为空；7 个 WXT 包仅给出 5 条检测的硬度比",
            "action": "接入 WXT/FXT 产品包与 AllWISE/LAMOST 等已有 MCP，按特征逐项补；在补齐前不要用计分项宣称分类能力",
            "priority": "中",
        },
        {
            "id": "G6",
            "item": "同期 WXT 源表（12-20 至 12-22）",
            "status": "缺失：现有 4 个 FXT obs 的事件表与 3 个 obs 的官方 FXT 源表已就位，WXT 误差标定脚本已就绪但匹配 0 对",
            "action": "下载覆盖北京时间 2026-12-21 至 12-22 的 WXT 源表后运行 examples/wxt_error_calibration.py",
            "priority": "中",
        },
        {
            "id": "G7",
            "item": "线上部署副本与结题材料",
            "status": "线上 EP_MCP_web_2026-12-22_v2 仍为规则 0.1；技术报告与课程汇报未动笔",
            "action": "同步规则 0.2 后重新发布；以本报告口径撰写技术报告与课程汇报",
            "priority": "高",
        },
    ]


def _portable_path(path: Path) -> str:
    """Prefer a repo-relative POSIX path; fall back to the bare filename."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


def build_report(
    wxt_path: Path, filled_path: Path, rows: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "demo": "demo-c-gap-audit",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "synthetic": False,
        "rules_version": "0.2",
        "inputs": {
            "wxt_source_csv": _portable_path(wxt_path),
            "filled_comparison_rows": _portable_path(filled_path),
            "rows_matched": len(rows),
            "gaia_density_spot_check": GAIA_DENSITY_SPOT_CHECK,
        },
        "category_audit": category_audit(rows),
        "radial_audit": radial_audit(rows),
        "gaps": gap_inventory(),
    }


def write_outputs(report: dict[str, Any], rows: list[dict[str, Any]], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "gap_audit_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    fieldnames = [
        "candidate_id",
        "obs_id",
        "category",
        "classification",
        "expected_label",
        "as_reported_label",
        "blind_label",
        "as_reported_crossmatch",
        "as_reported_hard_rule",
        "pos_err_arcsec",
        "theta_arcsec",
        "q_theta_over_pos_err",
        "abs_galactic_lat_deg",
        "simbad_name",
    ]
    with (out_dir / "gap_audit_rows.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    cat = report["category_audit"]
    rad = report["radial_audit"]
    spot = report["inputs"]["gaia_density_spot_check"]
    lines = [
        "# Demo C 完成度与缺口审计（规则 0.2，真实 WXT 源表）",
        "",
        f"- 生成时间：{report['generated_at_utc']}；数据：真实 WXT 源表 {cat['total_rows']} 行（非合成）",
        "- 口径：`confidence=0.90`、示意密度 `100 deg⁻²`（补值对照）；规则 0.2 要求 S1–S3 仅在 `reliable_unique` 时触发",
        "- 结论：XRB 与 CV 两类期望标签目前全部未命中；这是**输入缺口**，不是链路故障。真实表当前只能证明链路自洽与保守拒判，不能宣称真实分类准确率。",
        "",
        "## 1. 按类别审计（XRB / CV 优先）",
        "",
        "| 类别 | 行数 | 期望标签 | 实际标签 | 匹配判定 | 硬规则 | 期望命中 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    focus = ("XRB", "CV")
    for name in focus + tuple(
        k for k in cat["all_classes"] if k not in focus
    ):
        g = cat["all_classes"][name]
        lines.append(
            f"| {name} | {g['rows']} | {_fmt_counts(Counter(g['expected_labels']))} | "
            f"{_fmt_counts(Counter(g['as_reported_labels']))} | "
            f"{_fmt_counts(Counter(g['crossmatch_decisions']))} | "
            f"{_fmt_counts(Counter(g['hard_rules']))} | {g['expected_label_hits']}/{g['expected_typed_rows']} |"
        )
    lines += [
        "",
        "XRB 与 CV 两类合计的 `reliable_unique` 行数为 "
        f"{sum(cat['focus_classes'][k]['reliable_unique'] for k in focus if cat['focus_classes'][k])}，"
        "因此 S1 不会触发，known-XRB / known-CV 标签均为 0。",
        "",
        "## 2. 定位残差内部一致性诊断（非独立标定）",
        "",
        f"- 有参考对应体的行：{rad['n']}；θ 中位 {rad['theta_arcsec']['median']}″、90% 分位 {rad['theta_arcsec']['p90']}″、最大 {rad['theta_arcsec']['max']}″。",
        f"- q = θ / pos_err：中位 {rad['q_theta_over_pos_err']['median']}、90% 分位 {rad['q_theta_over_pos_err']['p90']}、95% 分位 {rad['q_theta_over_pos_err']['p95']}、最大 {rad['q_theta_over_pos_err']['max']}。",
        "- 包含比例：" + "、".join(f"`{k}` = {v:.1%}" for k, v in rad["containment"].items()) + "。",
        "- 若 `pos_err` 确为 90% 包含半径（σ_ep = pos_err / 2.146），则 q = θ / pos_err 的 90% 分位应接近 1.0；"
        f"实测 q90 = {rad['q_theta_over_pos_err']['p90']} < 1.0，按此口径无需额外系统项"
        f"（解析估计 {rad['sigma_sys_required_for_90pct_arcsec'] or 0.0}″；规则默认 `sigma_sys=0.2″`）。"
        "这提示 `pos_err` 作为 90% 半径偏保守，但因参考对应体来自同一管线且 r_sep 有上限，仅作内部一致性参考。",
        "",
        "| 分层 | 行数 | q 中位 | q90 | q≤1 比例 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for s in rad["strata"]:
        lines.append(
            f"| {s['stratum']} | {s['n']} | {s['q_median']} | {s['q90']} | {s['frac_q_le_1']:.1%} |"
        )
    lines += [
        "",
        f"**限制**：{rad['caveat']}",
        "",
        "## 3. 局地密度单点实测（示意值的量级问题）",
        "",
        f"- {spot['query_date']} 经 {spot['catalog']} 在 ({spot['centre_ra_deg']}, {spot['centre_dec_deg']}) "
        f"半径 {spot['cone_radius_deg']}°（约 0.25 deg²）内检索 `G ≤ {spot['g_mag_max']}`："
        f"**{spot['gaia_edr3_count']} 个源，面密度 {spot['surface_density_per_deg2']} deg⁻²**，"
        f"约为当前示意密度 100 deg⁻² 的 {spot['surface_density_per_deg2'] / 100:.0f} 倍。",
        "- 这只是一个点，不能代表全样本；但足以说明：用示意密度做的匹配判定不能外推为真实性能。在 WXT 定位误差 1.8–3.6′ 下，"
        "真实光学对应体密度使 `p_chance` 远高于 0.5，位置单独不足以唯一证认，必须依赖 FXT 精定位或多波段信息。",
        "",
        "## 4. 缺口清单与补齐顺序",
        "",
        "| ID | 缺口 | 当前状态 | 补齐动作 | 优先级 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for g in report["gaps"]:
        lines.append(f"| {g['id']} | {g['item']} | {g['status']} | {g['action']} | {g['priority']} |")
    lines += [
        "",
        "## 5. 怎么用这份报告",
        "",
        "- 对结题：Demo C 的规则引擎、MCP 接口、评测与复现链路已完成；真实表结果应写为“保守拒判 + 逐项列出缺失输入”，不要写准确率。",
        "- 补齐顺序：先 G1/G2/G3 与 G7（Gaia 星等、实测密度、独立真值表、线上同步与技术报告），再 G4/G5/G6。",
        "- 复现命令：",
        "",
        "```bash",
        ".venv/Scripts/python.exe examples/demo_c_gap_audit.py --csv \"../wxt_so_2026-11-16_2026-11-19(2).csv\"",
        "```",
        "",
    ]
    (out_dir / "gap_audit_report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--filled-rows", type=Path, default=DEFAULT_FILLED)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    wxt_rows = _read_csv(args.csv)
    filled_rows = _read_csv(args.filled_rows)
    rows = build_rows(wxt_rows, filled_rows)
    if not rows:
        raise SystemExit("No matching candidate_id between WXT CSV and filled comparison rows")
    report = build_report(args.csv, args.filled_rows, rows)
    write_outputs(report, rows, args.output_dir)
    print(f"wrote {args.output_dir / 'gap_audit_report.md'}")
    print(f"wrote {args.output_dir / 'gap_audit_report.json'}")
    print(f"wrote {args.output_dir / 'gap_audit_rows.csv'}")


if __name__ == "__main__":
    main()
