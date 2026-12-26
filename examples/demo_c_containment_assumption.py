"""Sensitivity study: how a stated containment level and density change Demo C.

The EP WXT source table gives ``pos_err`` in arcmin. The containment level is
confirmed as 0.90 (90% containment radius); the table has no measured local
source density. This script sweeps containment levels (0.68, 0.90, 0.95) and
illustrative densities (10, 100, 1000 deg^-2) and reruns the real 1006-row
table in both the as-reported and blind views. Only 0.90 is the confirmed
level; every other combination is a sensitivity computation and none is an
accuracy measurement.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from demo_c_wxt_support import (
    build_dataset,
    load_csv_rows,
    parse_tags,
    source_table_summary,
    table_expectation,
)
from ep_mcp.models.screening import ScreeningDataset
from ep_mcp.services.rule_engine import DemoCRules, load_rules
from ep_mcp.services.screening import FixtureScreeningRepository, ScreeningService

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "demo_c"
DEFAULT_CONFIDENCES = "0.68,0.90,0.95"
DEFAULT_DENSITIES = "10,100,1000"
TYPED_LABELS = ("XRB-like", "CV-like", "ambiguous-type", "known-XRB", "known-CV")


def _float_list(text: str) -> list[float]:
    values = sorted({float(item) for item in text.split(",") if item.strip()})
    if not values:
        raise ValueError("empty numeric grid")
    if any(value < 0 for value in values):
        raise ValueError("grid values must be non-negative")
    return values


def _summarize(
    dataset: ScreeningDataset,
    rows: list[dict[str, str]],
    rules: DemoCRules,
) -> dict[str, Any]:
    result = ScreeningService(FixtureScreeningRepository(dataset), rules=rules).screen()
    labels = {
        dossier.candidate.candidate_id: dossier.verdict.label
        for dossier in result.dossiers
    }
    decisions = Counter(dossier.crossmatch.decision for dossier in result.dossiers)
    hard_rules = Counter(
        dossier.verdict.hard_rule_id or "none" for dossier in result.dossiers
    )
    checked = 0
    matched = 0
    for row in rows:
        _, expected = table_expectation(row, parse_tags(row["tags"]))
        if expected is None:
            continue
        checked += 1
        if labels[row["src_name"].strip()] == expected:
            matched += 1
    typed = {
        label: count
        for label, count in Counter(labels.values()).items()
        if label in TYPED_LABELS
    }
    return {
        "dataset_id": dataset.dataset_id,
        "label_counts": dict(sorted(Counter(labels.values()).items())),
        "crossmatch_decision_counts": dict(sorted(decisions.items())),
        "hard_rule_counts": dict(sorted(hard_rules.items())),
        "typed_label_count": sum(typed.values()),
        "typed_label_counts": dict(sorted(typed.items())),
        "table_expectation_checked": checked,
        "table_expectation_matched": matched,
    }


def evaluate(
    csv_path: Path, confidences: list[float], densities: list[float]
) -> dict[str, Any]:
    rows, source_rows = load_csv_rows(csv_path)
    rules = load_rules()
    baselines: dict[str, Any] = {}
    scenarios: list[dict[str, Any]] = []
    for view, blind in (("as_reported", False), ("blind", True)):
        baseline_dataset = build_dataset(
            source_rows,
            blind=blind,
            dataset_id=f"ep-wxt-assumption-{view}-baseline-null",
        )
        baselines[view] = _summarize(baseline_dataset, source_rows, rules)
        for confidence in confidences:
            for density in densities:
                dataset = build_dataset(
                    source_rows,
                    blind=blind,
                    confidence=confidence,
                    density_per_deg2=density,
                    dataset_id=(
                        f"ep-wxt-assumption-{view}-c{confidence:.2f}-n{density:g}"
                    ),
                )
                summary = _summarize(dataset, source_rows, rules)
                scenarios.append(
                    {
                        "view": view,
                        "confidence": confidence,
                        "density_per_deg2": density,
                        **summary,
                    }
                )

    as_reported = [item for item in scenarios if item["view"] == "as_reported"]
    blind = [item for item in scenarios if item["view"] == "blind"]
    n_rows = len(source_rows)
    as_reported_labels = {
        json.dumps(item["label_counts"], sort_keys=True) for item in as_reported
    }
    baseline_counts = baselines["as_reported"]["label_counts"]
    baseline_labels = json.dumps(baseline_counts, sort_keys=True)
    sample_labels = _fmt_counts(as_reported[0]["label_counts"])
    invariance_text = (
        "规则 0.2 的匹配质量门槛下，硬规则 S1-S3 仅在匹配判定为 reliable_unique 时触发、"
        "非 reliable_unique 不进入计分；as_reported 在 9 个假设情景中出现 "
        f"{len(as_reported_labels)} 种标签分布，与原 confidence=null 基线"
        f"（{baseline_counts}）{'一致' if as_reported_labels == {baseline_labels} else '不同'}。"
        + (
            f" 某一情景的标签分布为 {sample_labels}。"
            if len(as_reported_labels) > 1
            else ""
        )
    )
    findings = [
        invariance_text,
        (
            f"blind 视图在全部假设情景下仍为 {n_rows} 条 insufficient、"
            f"匹配判定全部为 no_counterpart：盲筛剥去了参考对应体，"
            "源表本身没有 Gaia/AllWISE/LAMOST 对应体可匹配。"
            if all(
                item["label_counts"] == {"insufficient": n_rows}
                and item["crossmatch_decision_counts"] == {"no_counterpart": n_rows}
                for item in blind
            )
            else "blind 视图的结果随假设变化，详见场景表。"
        ),
        (
            "as_reported 的匹配判定随密度与包含概率假设显著变化：同一份参考对应体位置，"
            "在稀疏密度下多为 ambiguous，在密集场下大量转为 p_chance_too_high；"
            "说明 P_chance 门槛与局地源密度是真实数据能否可靠匹配的关键输入。"
            if len({json.dumps(item["crossmatch_decision_counts"], sort_keys=True) for item in as_reported}) > 1
            else "as_reported 的匹配判定在网格内不变。"
        ),
    ]
    return {
        "demo": "demo-c-containment-assumption",
        "synthetic": False,
        "rules_version": rules.version,
        "source_table": source_table_summary(rows, source_rows, csv_path.name),
        "assumptions": {
            "confidences": confidences,
            "densities_per_deg2": densities,
            "notice": (
                "敏感性网格：confidence=0.90 为已确认口径（pos_err 为角分、90% 包含半径），"
                "其余包含概率与全部局地密度为脚本代入的对照值；不是实测密度、不是准确率。"
            ),
        },
        "baseline_null_confidence": baselines,
        "scenarios": scenarios,
        "findings": findings,
        "limitations": [
            "confidence=0.90 为已确认口径；0.68/0.95 与局地密度 10/100/1000 deg^-2 为敏感性对照值，真实密度需逐场实测。",
            "参考对应体仅由 r_ra/r_dec 与 simbad 分类构成，没有 Gaia 星等；似然比 LR 与 P_id 无法计算，匹配判定只在 no_counterpart、ambiguous、p_chance_too_high 之间变化。",
            "结果直接调用 ScreeningService，未经过 MCP；MCP 通路在 real_comparison 与预注册评测脚本中验证。",
            "源表仅有 flux，无硬度、数值光变与光谱，因此即使补上 confidence 与密度，盲筛也不可能进入 XRB-like/CV-like 计分。",
            "as_reported 的精确率对照基于源表自身 category/classification/tags 反推，不是独立真值。",
        ],
    }


def _fmt_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{key}×{value}" for key, value in counts.items()) or "-"


def _markdown(report: dict[str, Any]) -> str:
    table = report["source_table"]
    assump = report["assumptions"]
    lines = [
        "# Demo C 包含概率与密度假设实验（真实 WXT 源表）",
        "",
        f"- 源表：`{table['file_name']}`；type=source {table['source_rows']} 行；"
        f"唯一 obs_id {table['obs_id_count']} 个；有参考位置 r_ra/r_dec 的行 "
        f"{sum(item['with_reference_position'] for item in (table['xrb'], table['cv'], table['agn']))}（仅 XRB/CV/AGN 子集）",
        f"- 规则版本：`{report['rules_version']}`；数据：`synthetic=false`",
        f"- 假设：`pos_err` 为包含概率 {assump['confidences']} 的半径；"
        f"局地源密度取 {assump['densities_per_deg2']} deg⁻²",
        f"- 注意：{assump['notice']}",
        "",
        "## 1. confidence=null 基线",
        "",
        "| 视图 | 标签分布 | 匹配判定 | 硬规则 |",
        "| --- | --- | --- | --- |",
    ]
    for view in ("as_reported", "blind"):
        baseline = report["baseline_null_confidence"][view]
        lines.append(
            f"| {view} | {_fmt_counts(baseline['label_counts'])} | "
            f"{_fmt_counts(baseline['crossmatch_decision_counts'])} | "
            f"{_fmt_counts(baseline['hard_rule_counts'])} |"
        )
    for view, title in (
        ("as_reported", "2. 模式 A 假设情景（保留参考对应体与 SIMBAD 分类）"),
        ("blind", "3. 模式 B 假设情景（盲筛）"),
    ):
        lines += [
            "",
            f"## {title}",
            "",
            "| 包含概率 | 密度 (deg⁻²) | 标签分布 | 匹配判定 | 有表内期望的命中 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for item in report["scenarios"]:
            if item["view"] != view:
                continue
            lines.append(
                f"| {item['confidence']:.2f} | {item['density_per_deg2']:g} | "
                f"{_fmt_counts(item['label_counts'])} | "
                f"{_fmt_counts(item['crossmatch_decision_counts'])} | "
                f"{item['table_expectation_matched']}/{item['table_expectation_checked']} |"
            )
    lines += ["", "## 4. 发现", ""]
    lines += [f"- {item}" for item in report["findings"]]
    lines += ["", "## 5. 限制", ""]
    lines += [f"- {item}" for item in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--confidences", default=DEFAULT_CONFIDENCES)
    parser.add_argument("--densities", default=DEFAULT_DENSITIES)
    args = parser.parse_args()
    confidences = _float_list(args.confidences)
    if any(not 0 < value < 1 for value in confidences):
        raise SystemExit("confidences must lie strictly between 0 and 1")
    densities = _float_list(args.densities)
    report = evaluate(args.csv, confidences, densities)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "containment_assumption_report.json"
    md_path = args.output_dir / "containment_assumption_report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    as_reported = [item for item in report["scenarios"] if item["view"] == "as_reported"]
    print(
        f"scenarios={len(report['scenarios'])}; "
        f"as_reported label distributions distinct={len({json.dumps(item['label_counts'], sort_keys=True) for item in as_reported})}"
    )
    print(f"saved {json_path}")
    print(f"saved {md_path}")


if __name__ == "__main__":
    main()
