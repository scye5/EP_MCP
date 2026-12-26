"""Permutation controls for the Demo C synthetic evaluation set.

Two controls test whether the pipeline actually uses the supplied features
instead of leaking labels or candidate IDs:

* ``label_permutation`` shuffles the expected labels across the 30 cases while
  keeping the predictions fixed; accuracy must collapse to the chance level
  implied by the label distribution.
* ``counterpart_permutation`` deranges the counterpart lists across cases
  (geometry/feature control): each candidate keeps its position and X-ray
  properties but receives another candidate's counterparts. Accuracy must fall
  far below the observed 30/30.

These controls only validate that the pipeline depends on its inputs on the
synthetic fixture; they say nothing about accuracy on real EP data.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

from ep_mcp.models.screening import ScreeningDataset
from ep_mcp.services.rule_engine import DemoCRules, load_rules
from ep_mcp.services.screening import FixtureScreeningRepository, ScreeningService

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "demo_c"


def _labels(dataset: ScreeningDataset, rules: DemoCRules) -> dict[str, str]:
    result = ScreeningService(FixtureScreeningRepository(dataset), rules=rules).screen()
    return {
        dossier.candidate.candidate_id: dossier.verdict.label
        for dossier in result.dossiers
    }


def _accuracy(
    candidate_ids: list[str],
    truth: dict[str, str],
    predicted: dict[str, str],
) -> float:
    hits = sum(1 for cid in candidate_ids if predicted[cid] == truth[cid])
    return hits / len(candidate_ids)


def _derangement(n: int, rng: random.Random) -> list[int]:
    """Return a permutation of ``range(n)`` with no fixed points."""
    if n < 2:
        raise ValueError("a derangement needs at least two items")
    indices = list(range(n))
    while True:
        rng.shuffle(indices)
        if all(index != position for position, index in enumerate(indices)):
            return indices


def _permute_counterparts(
    dataset: ScreeningDataset, cases: list[Any], mapping: list[int]
) -> ScreeningDataset:
    new_cases = []
    for case, donor_index in zip(cases, mapping, strict=True):
        donor = cases[donor_index]
        candidate = case.candidate.model_copy(
            update={"counterparts": list(donor.candidate.counterparts)}
        )
        new_cases.append(case.model_copy(update={"candidate": candidate}))
    return ScreeningDataset.model_construct(
        dataset_id=dataset.dataset_id,
        version=dataset.version,
        synthetic=dataset.synthetic,
        description=dataset.description,
        provenance=dataset.provenance,
        cases=new_cases,
    )


def evaluate(
    *,
    label_permutations: int,
    geometry_permutations: int,
    seed: int,
) -> dict[str, Any]:
    repository = FixtureScreeningRepository.bundled()
    dataset = repository.dataset
    rules = load_rules()
    cases = list(dataset.cases)
    candidate_ids = [case.candidate.candidate_id for case in cases]
    truth = {
        case.candidate.candidate_id: case.evaluation.expected_label for case in cases
    }
    baseline = _labels(dataset, rules)
    observed = _accuracy(candidate_ids, truth, baseline)
    rng = random.Random(seed)

    # Control 1: permute expected labels, keep predictions fixed.
    labels_pool = [truth[cid] for cid in candidate_ids]
    label_null: list[float] = []
    for _ in range(label_permutations):
        shuffled = labels_pool[:]
        rng.shuffle(shuffled)
        permuted_truth = dict(zip(candidate_ids, shuffled, strict=True))
        label_null.append(_accuracy(candidate_ids, permuted_truth, baseline))
    label_exceed = sum(1 for value in label_null if value >= observed - 1e-12)
    label_control = {
        "control": "label_permutation",
        "description": "打乱 30 条案例的期望标签，预测固定不变；检验指标本身的随机一致水平。",
        "n_permutations": label_permutations,
        "null_mean": round(sum(label_null) / len(label_null), 4),
        "null_p95": round(sorted(label_null)[max(0, int(0.95 * len(label_null)) - 1)], 4),
        "null_max": round(max(label_null), 4),
        "n_ge_observed": label_exceed,
        "empirical_p": round((1 + label_exceed) / (label_permutations + 1), 6),
    }

    # Control 2: derange counterpart lists across cases, keep truth fixed.
    geometry_null: list[float] = []
    geometry_example_counts: Counter[str] = Counter()
    for index in range(geometry_permutations):
        mapping = _derangement(len(cases), rng)
        permuted = _permute_counterparts(dataset, cases, mapping)
        labels = _labels(permuted, rules)
        geometry_null.append(_accuracy(candidate_ids, truth, labels))
        if index == 0:
            geometry_example_counts = Counter(labels.values())
    geometry_exceed = sum(1 for value in geometry_null if value >= observed - 1e-12)
    geometry_control = {
        "control": "counterpart_permutation",
        "description": (
            "把 30 条案例的对应体列表随机错排（无不动点），候选位置与 X 射线属性不变，"
            "期望标签不变；检验规则是否真的依赖对应体与匹配几何。"
        ),
        "n_permutations": geometry_permutations,
        "null_mean": round(sum(geometry_null) / len(geometry_null), 4),
        "null_p95": round(
            sorted(geometry_null)[max(0, int(0.95 * len(geometry_null)) - 1)], 4
        ),
        "null_max": round(max(geometry_null), 4),
        "n_ge_observed": geometry_exceed,
        "empirical_p": round((1 + geometry_exceed) / (geometry_permutations + 1), 6),
        "example_label_counts": dict(sorted(geometry_example_counts.items())),
    }

    rules_version = rules.version
    return {
        "demo": "demo-c-permutation-control",
        "synthetic": True,
        "rules_version": rules_version,
        "dataset_id": dataset.dataset_id,
        "n_cases": len(cases),
        "seed": seed,
        "observed_label_accuracy": round(observed, 4),
        "observed_label_counts": dict(sorted(Counter(baseline.values()).items())),
        "controls": [label_control, geometry_control],
        "notes": [
            "置换对照只在 30 条合成案例上检验管线是否依赖输入特征、排除标签泄漏；",
            "经验 p = (1 + 零分布中不低于观测值的次数) / (置换次数 + 1)，零分布由固定随机种子生成；",
            "任何数值都不代表真实 EP 数据上的准确率。",
        ],
    }


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Demo C 置换对照（合成评测集）",
        "",
        f"- 数据集：`{report['dataset_id']}`；规则版本 `{report['rules_version']}`；"
        f"案例数 {report['n_cases']}；随机种子 {report['seed']}",
        f"- 观测标签准确率：{report['observed_label_accuracy']:.4f}；"
        f"标签分布：{', '.join(f'{k}×{v}' for k, v in report['observed_label_counts'].items())}",
        "",
        "| 对照 | 置换次数 | 零分布均值 | 零分布 95 分位 | 零分布最大 | 经验 p |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for control in report["controls"]:
        lines.append(
            f"| {control['control']} | {control['n_permutations']} | "
            f"{control['null_mean']:.4f} | {control['null_p95']:.4f} | "
            f"{control['null_max']:.4f} | {control['empirical_p']:.6f} |"
        )
    lines += ["", "## 说明", ""]
    lines += [f"- {control['control']}：{control['description']}" for control in report["controls"]]
    lines += ["", "## 边界", ""]
    lines += [f"- {note}" for note in report["notes"]]
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--label-permutations", type=int, default=2000)
    parser.add_argument("--geometry-permutations", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20261222)
    args = parser.parse_args()
    if args.label_permutations < 1 or args.geometry_permutations < 1:
        raise SystemExit("permutation counts must be positive")
    report = evaluate(
        label_permutations=args.label_permutations,
        geometry_permutations=args.geometry_permutations,
        seed=args.seed,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "permutation_report.json"
    md_path = args.output_dir / "permutation_report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    for control in report["controls"]:
        print(
            f"{control['control']}: null_mean={control['null_mean']:.4f} "
            f"empirical_p={control['empirical_p']:.6f}"
        )
    print(f"saved {json_path}")
    print(f"saved {md_path}")


if __name__ == "__main__":
    main()
