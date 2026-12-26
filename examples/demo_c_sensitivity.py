"""One-at-a-time threshold sensitivity scan for Demo C on the synthetic set.

Each scenario perturbs one localization, crossmatch or scoring parameter and
reruns the 30-case bundled fixture. The report lists label accuracy and how
many cases flip relative to the baseline rule book. It shows how close the
synthetic cases sit to the rule boundaries; it is not a real-sky accuracy
estimate and it does not re-calibrate the thresholds.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ep_mcp.models.screening import ScreeningDataset
from ep_mcp.services.rule_engine import DemoCRules, load_rules
from ep_mcp.services.screening import FixtureScreeningRepository, ScreeningService

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "demo_c"

SCENARIOS: list[tuple[str, float]] = [
    ("localization.radius_scale", 0.2),
    ("localization.radius_scale", 0.5),
    ("localization.radius_scale", 0.7),
    ("localization.radius_scale", 0.8),
    ("localization.radius_scale", 0.9),
    ("localization.radius_scale", 1.1),
    ("localization.radius_scale", 1.25),
    ("localization.radius_scale", 1.5),
    ("localization.radius_scale", 1.8),
    ("localization.confidence", 0.68),
    ("localization.confidence", 0.8),
    ("localization.confidence", 0.95),
    ("localization.confidence", 0.99),
    ("field.density_scale", 0.1),
    ("field.density_scale", 0.5),
    ("field.density_scale", 2.0),
    ("field.density_scale", 5.0),
    ("field.density_scale", 10.0),
    ("field.density_scale", 100.0),
    ("crossmatch.k_match", 1.0),
    ("crossmatch.k_match", 1.5),
    ("crossmatch.k_match", 2.0),
    ("crossmatch.k_match", 2.5),
    ("crossmatch.k_match", 3.5),
    ("crossmatch.k_match", 4.0),
    ("crossmatch.k_match", 5.0),
    ("crossmatch.sigma_sys_arcsec", 0.05),
    ("crossmatch.sigma_sys_arcsec", 0.5),
    ("crossmatch.sigma_sys_arcsec", 1.0),
    ("crossmatch.sigma_sys_arcsec", 3.0),
    ("crossmatch.p_chance_max", 0.05),
    ("crossmatch.p_chance_max", 0.1),
    ("crossmatch.p_chance_max", 0.2),
    ("crossmatch.p_chance_max", 0.3),
    ("crossmatch.p_chance_max", 0.4),
    ("crossmatch.p_chance_max", 0.6),
    ("crossmatch.p_chance_max", 0.7),
    ("crossmatch.p_chance_max", 0.8),
    ("crossmatch.p_id_reliable", 0.5),
    ("crossmatch.p_id_reliable", 0.8),
    ("crossmatch.p_id_reliable", 0.95),
    ("crossmatch.p_id_reliable", 0.99),
    ("scoring.score_high", 50.0),
    ("scoring.score_high", 60.0),
    ("scoring.score_high", 65.0),
    ("scoring.score_high", 75.0),
    ("scoring.score_high", 80.0),
    ("scoring.score_candidate", 30.0),
    ("scoring.score_candidate", 40.0),
    ("scoring.score_candidate", 60.0),
    ("scoring.completeness_min", 0.1),
    ("scoring.completeness_min", 0.2),
    ("scoring.completeness_min", 0.3),
    ("scoring.completeness_min", 0.5),
    ("scoring.type_ambiguity_margin", 1.0),
    ("scoring.type_ambiguity_margin", 5.0),
    ("scoring.type_ambiguity_margin", 25.0),
    ("scoring.type_ambiguity_margin", 40.0),
]


def _perturb_dataset(
    dataset: ScreeningDataset, parameter: str, value: float
) -> ScreeningDataset:
    cases = []
    for case in dataset.cases:
        candidate = case.candidate
        localization = candidate.localization
        field = candidate.field
        if parameter == "localization.radius_scale":
            localization = localization.model_copy(
                update={"radius_arcsec": localization.radius_arcsec * value}
            )
        elif parameter == "localization.confidence":
            localization = localization.model_copy(update={"confidence": value})
        elif parameter == "field.density_scale":
            density = field.local_density_per_deg2
            if density is None:
                raise ValueError("density_scale scenario needs a case density")
            field = field.model_copy(
                update={"local_density_per_deg2": density * value}
            )
        else:
            raise ValueError(f"unsupported dataset parameter: {parameter}")
        cases.append(
            case.model_copy(
                update={
                    "candidate": candidate.model_copy(
                        update={"localization": localization, "field": field}
                    )
                }
            )
        )
    return ScreeningDataset.model_construct(
        dataset_id=dataset.dataset_id,
        version=dataset.version,
        synthetic=dataset.synthetic,
        description=dataset.description,
        provenance=dataset.provenance,
        cases=cases,
    )


def _labels(dataset: ScreeningDataset, rules: DemoCRules) -> dict[str, str]:
    result = ScreeningService(FixtureScreeningRepository(dataset), rules=rules).screen()
    return {
        dossier.candidate.candidate_id: dossier.verdict.label
        for dossier in result.dossiers
    }


def _perturb_rules(rules: DemoCRules, parameter: str, value: float) -> DemoCRules:
    group, key = parameter.split(".")
    if group == "crossmatch":
        updated = rules.crossmatch.model_copy(update={key: value})
        return rules.model_copy(update={"crossmatch": updated})
    if group == "scoring":
        updated = rules.scoring.model_copy(update={key: value})
        return rules.model_copy(update={"scoring": updated})
    raise ValueError(f"unsupported rule parameter: {parameter}")


def evaluate() -> dict[str, Any]:
    repository = FixtureScreeningRepository.bundled()
    dataset = repository.dataset
    rules = load_rules()
    cases = list(dataset.cases)
    candidate_ids = [case.candidate.candidate_id for case in cases]
    truth = {
        case.candidate.candidate_id: case.evaluation.expected_label for case in cases
    }
    baseline = _labels(dataset, rules)
    correct = sum(1 for cid in candidate_ids if baseline[cid] == truth[cid])

    scenarios: list[dict[str, Any]] = []
    for parameter, value in SCENARIOS:
        if parameter.startswith(("localization.", "field.")):
            scenario_dataset = _perturb_dataset(dataset, parameter, value)
            scenario_rules = rules
        else:
            scenario_dataset = dataset
            scenario_rules = _perturb_rules(rules, parameter, value)
        labels = _labels(scenario_dataset, scenario_rules)
        scenario_correct = sum(1 for cid in candidate_ids if labels[cid] == truth[cid])
        flipped = sorted(cid for cid in candidate_ids if labels[cid] != baseline[cid])
        scenarios.append(
            {
                "parameter": parameter,
                "value": value,
                "label_counts": dict(sorted(Counter(labels.values()).items())),
                "correct": scenario_correct,
                "total": len(candidate_ids),
                "label_accuracy": round(scenario_correct / len(candidate_ids), 4),
                "flipped_vs_baseline": len(flipped),
                "flipped_candidate_ids": flipped,
            }
        )

    return {
        "demo": "demo-c-sensitivity",
        "synthetic": True,
        "rules_version": rules.version,
        "dataset_id": dataset.dataset_id,
        "baseline": {
            "label_counts": dict(sorted(Counter(baseline.values()).items())),
            "correct": correct,
            "total": len(candidate_ids),
            "label_accuracy": round(correct / len(candidate_ids), 4),
        },
        "scenarios": scenarios,
        "notes": [
            "单参数逐一扰动（OAT）：每次只改一项数据集属性（定位半径缩放、confidence、密度缩放）或规则参数（匹配/计分阈值），其余保持当前值；",
            "label_accuracy 与观测标签对比，只说明 30 条合成案例距规则边界的远近，不代表真实数据准确率；",
            "翻转数依赖合成案例的构造，不用于外推阈值优劣或重新标定阈值；",
        ],
    }


def _markdown(report: dict[str, Any]) -> str:
    baseline = report["baseline"]
    lines = [
        "# Demo C 阈值敏感性扫描（合成评测集）",
        "",
        f"- 数据集：`{report['dataset_id']}`；规则版本 `{report['rules_version']}`；"
        f"基线准确率 {baseline['label_accuracy']:.4f}（{baseline['correct']}/{baseline['total']}）；"
        f"基线标签分布：{', '.join(f'{k}×{v}' for k, v in baseline['label_counts'].items())}",
        "",
        "| 参数 | 取值 | 准确率 | 命中/总数 | 相对基线翻转 | 标签分布 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for scenario in report["scenarios"]:
        counts = ", ".join(
            f"{key}×{value}" for key, value in scenario["label_counts"].items()
        )
        lines.append(
            f"| `{scenario['parameter']}` | {scenario['value']} | "
            f"{scenario['label_accuracy']:.4f} | "
            f"{scenario['correct']}/{scenario['total']} | "
            f"{scenario['flipped_vs_baseline']} | {counts} |"
        )
    lines += ["", "## 说明", ""]
    lines += [f"- {note}" for note in report["notes"]]
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    report = evaluate()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "sensitivity_report.json"
    md_path = args.output_dir / "sensitivity_report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    flipped = [s for s in report["scenarios"] if s["flipped_vs_baseline"] > 0]
    print(
        f"baseline accuracy={report['baseline']['label_accuracy']:.4f}; "
        f"{len(flipped)}/{len(report['scenarios'])} scenarios flip at least one case"
    )
    print(f"saved {json_path}")
    print(f"saved {md_path}")


if __name__ == "__main__":
    main()
