"""Rerun the Demo C real-table comparison with the confirmed localization confidence.

The EP WXT source table gives ``pos_err`` in arcmin. The EP side confirmed that
it is the 90% containment radius, so ``confidence=0.90`` is no longer a
placeholder. The table still has no local source density; this script adds an
illustrative density and reruns both the as-reported and blind views through a
real in-memory MCP session calling ``screen_ep_candidates``.

The original ``real_comparison_*`` outputs keep ``confidence=null`` and are not
modified. The local density is still a placeholder, not a measured value, and
the result is not an accuracy claim.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
from pathlib import Path
from typing import Any

from demo_c_real_comparison import (
    DEFAULT_OUTPUT_DIR,
    _run_mode,
    _summarize_mode,
    _verification_sources,
)
from demo_c_wxt_support import (
    build_dataset,
    load_csv_rows,
    parse_tags,
    source_table_summary,
    table_expectation,
)

FILLED_CSV_COLUMNS = (
    "candidate_id",
    "obs_id",
    "ra",
    "dec",
    "pos_err_arcmin",
    "imputed_confidence",
    "assumed_density_per_deg2",
    "flux_erg_cm2_s",
    "significance",
    "simbad_name",
    "category",
    "classification",
    "tags",
    "expected_label",
    "as_reported_label",
    "blind_label",
    "as_reported_crossmatch",
    "blind_crossmatch",
    "as_reported_hard_rule",
    "blind_hard_rule",
)
LOW_QUALITY_DECISIONS = ("ambiguous", "p_chance_too_high")


def _hard_rules(stored: dict[str, Any]) -> dict[str, str | None]:
    return {
        dossier["candidate"]["candidate_id"]: dossier["verdict"]["hard_rule_id"]
        for dossier in stored["dossiers"]
    }


def _fmt_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{key}×{value}" for key, value in counts.items()) or "-"


def _write_rows_csv(
    path: Path,
    source_rows: list[dict[str, str]],
    labels: dict[str, dict[str, str]],
    decisions: dict[str, dict[str, str]],
    hard_rules: dict[str, dict[str, str | None]],
    confidence: float,
    density: float,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FILLED_CSV_COLUMNS)
        for row in source_rows:
            candidate_id = row["src_name"].strip()
            tags = parse_tags(row["tags"])
            _, expected = table_expectation(row, tags)
            writer.writerow(
                [
                    candidate_id,
                    row["obs_id"],
                    row["ra"],
                    row["dec"],
                    row["pos_err"],
                    f"{confidence:g}",
                    f"{density:g}",
                    row["flux"],
                    row["significance"],
                    row["simbad_name"],
                    row["category"],
                    row["classification"],
                    "|".join(tags),
                    expected or "",
                    labels["as_reported"][candidate_id],
                    labels["blind"][candidate_id],
                    decisions["as_reported"][candidate_id],
                    decisions["blind"][candidate_id],
                    hard_rules["as_reported"][candidate_id] or "",
                    hard_rules["blind"][candidate_id] or "",
                ]
            )


def _markdown(report: dict[str, Any]) -> str:
    table = report["source_table"]
    assumptions = report["assumptions"]
    modes = report["modes"]
    lines = [
        "# Demo C 补值假设对照（真实 WXT 源表）",
        "",
        f"- 源表：`{table['file_name']}`（总 {table['total_rows']} 行；"
        f"type=source {table['source_rows']} 行，{table['obs_id_count']} 个 obs_id）",
        f"- 规则版本：`{report['rules_version']}`；数据：`synthetic=false`",
        f"- 入口：{report['via']}",
        f"- 补值假设：`pos_err`（角分）视为包含概率 {assumptions['confidence']:g} "
        f"的误差半径，即 `confidence={assumptions['confidence']:g}`；"
        f"局地源密度取 `{assumptions['density_per_deg2']:g} deg⁻²`",
        f"- 注意：{assumptions['notice']}",
        "",
        "## 1. 补值前后对照",
        "",
        "| 视图 | 口径 | 标签分布 | 匹配判定 | 硬规则 | 期望命中 | 有类型标签行数 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for view in ("as_reported", "blind"):
        for key, label in (
            ("baseline_null_confidence", "原样（confidence=null，密度=null）"),
            (
                "filled",
                f"补值（confidence={assumptions['confidence']:g}，"
                f"密度={assumptions['density_per_deg2']:g} deg⁻²）",
            ),
        ):
            mode = modes[view][key]
            lines.append(
                f"| {view} | {label} | {_fmt_counts(mode['label_counts'])} | "
                f"{_fmt_counts(mode['crossmatch_decision_counts'])} | "
                f"{_fmt_counts(mode['hard_rule_counts'])} | "
                f"{mode['expected_matched']}/{mode['expected_checked']} | "
                f"{mode['typed_label_count']} |"
            )
    lines += [
        "",
        "## 2. 补值后分组（as_reported）",
        "",
        "| 源表分组 | 行数 | 源表期望标签 | 实际标签分布 | 期望命中 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for group in modes["as_reported"]["filled"]["expectation_groups"]:
        expected = group["expected_label"] or "无（不参与打分）"
        hit = (
            f"{group['matched']}/{group['n']}"
            if group["expected_label"] is not None
            else "-"
        )
        lines.append(
            f"| {group['description']} | {group['n']} | {expected} | "
            f"{_fmt_counts(group['predicted'])} | {hit} |"
        )
    lines += [
        "",
        "## 3. 三个文献验证源在真实表内的重算结果（补值后）",
        "",
        "| 源 | 表内行数 | obs 数 | pos_err（′） | flux（erg/cm²/s） | 显著性 | category/classification | 原样模式标签 | 盲筛标签 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in report["verification_sources"]:
        if not item["in_table"]:
            lines.append(f"| {item['name']} | 0 | - | - | - | - | - | - | - |")
            continue
        lines.append(
            "| {name} | {rows} | {obs} | {pe} | {flux} | {sig} | {cls} | {asrep} | {blind} |".format(
                name=item["name"],
                rows=item["rows"],
                obs=item["obs_ids"],
                pe="–".join(str(round(v, 2)) for v in item["pos_err_arcmin_range"]),
                flux="–".join(f"{v:.2e}" for v in item["flux_erg_cm2_s_range"]),
                sig="–".join(str(v) for v in item["significance_range"]),
                cls=" / ".join(item["categories"] + item["classifications"]),
                asrep=", ".join(
                    f"{k}×{v}" for k, v in item["as_reported_label_counts"].items()
                ) or "无",
                blind=", ".join(
                    f"{k}×{v}" for k, v in item["blind_label_counts"].items()
                ) or "无",
            )
        )
    lines += ["", "## 4. 发现", ""]
    lines += [f"- {item}" for item in report["findings"]]
    lines += ["", "## 5. 限制", ""]
    lines += [f"- {item}" for item in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


def _findings(
    modes: dict[str, dict[str, Any]],
    non_insufficient_low_quality: int,
    expected_matched: int,
    expected_checked: int,
    assumptions: dict[str, float],
) -> list[str]:
    base_ar = modes["as_reported"]["baseline_null_confidence"]
    filled_ar = modes["as_reported"]["filled"]
    filled_bl = modes["blind"]["filled"]
    findings = [
        (
            "as_reported：confidence=null 时标签分布为 "
            f"{_fmt_counts(base_ar['label_counts'])}；补值后变为 "
            f"{_fmt_counts(filled_ar['label_counts'])}，"
            f"有类型标签 {filled_ar['typed_label_count']} 行。"
        ),
        (
            f"补值后 as_reported 匹配判定为 {_fmt_counts(filled_ar['crossmatch_decision_counts'])}，"
            f"硬规则命中 {_fmt_counts(filled_ar['hard_rule_counts'])}；"
            "规则 0.2 要求 S1-S3 仅在匹配判定为 reliable_unique 时触发、非 reliable_unique "
            "不进入计分，因此匹配判定为 ambiguous 或 p_chance_too_high 的行给出非 insufficient "
            f"标签的数量为 {non_insufficient_low_quality} 行。"
        ),
        (
            f"有表内期望的 {expected_checked} 行中命中 {expected_matched} 行；"
            "该期望取自源表 category/classification/tags，与 as_reported 的参考"
            "对应体同源，不是独立真值，因此只说明链路自洽，不能当作真实准确率。"
        ),
    ]
    if filled_bl["label_counts"] == {"insufficient": filled_bl["total"]}:
        findings.append(
            f"blind：补值后仍为 {filled_bl['total']} 行全 insufficient、"
            f"匹配判定 {_fmt_counts(filled_bl['crossmatch_decision_counts'])}；"
            "盲筛剥去参考对应体，源表自身没有 Gaia/AllWISE/LAMOST 对应体可匹配。"
        )
    else:
        findings.append(
            f"blind：补值后标签分布 {_fmt_counts(filled_bl['label_counts'])}。"
        )
    findings.append(
        f"本报告只跑了一组值（confidence={assumptions['confidence']:g}（已确认），"
        f"密度={assumptions['density_per_deg2']:g} deg⁻²（示意））；"
        "不同包含概率与密度的影响见 containment_assumption_report。"
    )
    return findings


async def _build(
    csv_path: Path, confidence: float, density: float
) -> tuple[dict[str, Any], list[dict[str, str]], dict[str, dict[str, str]], dict[str, dict[str, str]], dict[str, dict[str, str | None]]]:
    rows, source_rows = load_csv_rows(csv_path)
    rows_by_id = {row["src_name"].strip(): row for row in source_rows}

    modes: dict[str, dict[str, Any]] = {}
    labels: dict[str, dict[str, str]] = {}
    decisions: dict[str, dict[str, str]] = {}
    hard_rules: dict[str, dict[str, str | None]] = {}
    for view, blind in (("as_reported", False), ("blind", True)):
        baseline_stored = await _run_mode(
            build_dataset(
                source_rows,
                blind=blind,
                dataset_id=f"ep-wxt-filled-{view}-baseline-null",
            )
        )
        filled_stored = await _run_mode(
            build_dataset(
                source_rows,
                blind=blind,
                confidence=confidence,
                density_per_deg2=density,
                dataset_id=(
                    f"ep-wxt-filled-{view}-c{confidence:.2f}-n{density:g}"
                ),
            )
        )
        baseline_summary, _, _ = _summarize_mode(baseline_stored, rows_by_id)
        filled_summary, filled_labels, filled_decisions = _summarize_mode(
            filled_stored, rows_by_id
        )
        modes[view] = {
            "baseline_null_confidence": baseline_summary,
            "filled": filled_summary,
        }
        labels[view] = filled_labels
        decisions[view] = filled_decisions
        hard_rules[view] = _hard_rules(filled_stored)

    non_insufficient_low_quality = sum(
        1
        for candidate_id, label in labels["as_reported"].items()
        if label != "insufficient"
        and decisions["as_reported"][candidate_id] in LOW_QUALITY_DECISIONS
    )
    assumptions = {
        "confidence": confidence,
        "density_per_deg2": density,
        "notice": (
            "假设情景：局地源密度由脚本代入（示意值）；confidence 采用已确认口径 0.90"
            "（pos_err 单位为角分，为 90% 包含半径，由 EP 侧确认）；"
            "不是实测密度、不是准确率。"
        ),
    }
    filled_ar = modes["as_reported"]["filled"]
    report = {
        "demo": "demo-c-filled-comparison",
        "synthetic": False,
        "via": "MCP screen_ep_candidates (in-memory session, custom real-data repository)",
        "rules_version": filled_ar["rules_version"],
        "source_table": source_table_summary(rows, source_rows, csv_path.name),
        "assumptions": assumptions,
        "modes": modes,
        "verification_sources": _verification_sources(source_rows, labels),
        "findings": _findings(
            modes,
            non_insufficient_low_quality,
            filled_ar["expected_matched"],
            filled_ar["expected_checked"],
            assumptions,
        ),
        "limitations": [
            "confidence=0.90 为已确认口径（pos_err 为角分、90% 包含半径）；局地源密度由脚本代入的示意值，非实测，需逐场实测；本报告不是准确率。",
            "源表期望标签由 category/classification/tags 推出，与 as_reported 参考对应体同源，不是独立真值；盲筛已剥离这些字段。",
            "源表无硬度、数值光变与光谱；即使补上 confidence/密度，blind 视图也缺少 XRB-like/CV-like 计分所需特征。",
            "本报告 density 只跑一组示意值；不同密度与包含概率的影响见 containment_assumption_report，独立真值评测见 demo_c_preregistered_eval.py。",
            "原始 CSV 不入库；脚本通过 --csv 读取，逐行明细写入 filled_comparison_rows.csv。",
        ],
    }
    return report, source_rows, labels, decisions, hard_rules


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--csv",
        type=Path,
        required=True,
        help="Path to wxt_so_*.csv exported from the EP data centre.",
    )
    parser.add_argument("--confidence", type=float, default=0.9)
    parser.add_argument("--density-per-deg2", type=float, default=100.0)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for filled_comparison_report.{json,md} and rows CSV.",
    )
    args = parser.parse_args()
    if not 0 < args.confidence < 1:
        raise SystemExit("confidence must lie strictly between 0 and 1")
    if args.density_per_deg2 <= 0:
        raise SystemExit("density-per-deg2 must be positive")
    report, source_rows, labels, decisions, hard_rules = asyncio.run(
        _build(args.csv, args.confidence, args.density_per_deg2)
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "filled_comparison_report.json"
    md_path = args.output_dir / "filled_comparison_report.md"
    rows_path = args.output_dir / "filled_comparison_rows.csv"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    _write_rows_csv(
        rows_path,
        source_rows,
        labels,
        decisions,
        hard_rules,
        args.confidence,
        args.density_per_deg2,
    )
    filled_ar = report["modes"]["as_reported"]["filled"]
    filled_bl = report["modes"]["blind"]["filled"]
    print(
        f"as_reported filled: {filled_ar['label_counts']}; "
        f"expected {filled_ar['expected_matched']}/{filled_ar['expected_checked']}"
    )
    print(
        f"blind filled: {filled_bl['label_counts']}; "
        f"typed labels {filled_bl['typed_label_count']}"
    )
    print(f"saved {json_path}")
    print(f"saved {md_path}")
    print(f"saved {rows_path}")


if __name__ == "__main__":
    main()
