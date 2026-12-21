"""Evaluate Demo C on the 30-case dataset and write JSON/Markdown reports."""

from __future__ import annotations

import argparse
from pathlib import Path

from ep_mcp.services.screening import FixtureScreeningRepository, ScreeningService
from ep_mcp.services.screening_evaluation import EvaluationReport, evaluate_dataset

ROOT = Path(__file__).resolve().parents[1]


def _markdown(report: EvaluationReport) -> str:
    def status(passed: bool | None) -> str:
        if passed is None:
            return "-"
        return "PASS" if passed else "FAIL"

    lines = [
        "# Demo C evaluation report",
        "",
        f"- dataset: `{report.dataset_id}` (synthetic={report.synthetic})",
        f"- rules version: `{report.rules_version}`",
        f"- cases: {report.total}",
        f"- label accuracy: {report.label_accuracy:.2%} "
        f"(nearest-neighbour baseline {report.baseline_label_accuracy:.2%}, "
        f"gain {report.improvement_pp:+.2f} pp)",
        f"- counterpart accuracy: {report.counterpart_accuracy:.2%} "
        f"over {report.counterpart_sample} reliable_unique cases (P_id >= 0.9)",
        f"- insufficient recall: {report.insufficient_recall:.2%}",
        f"- traceability: {report.traceability_rate:.2%}; provenance: {report.provenance_rate:.2%}",
        f"- latency: mean {report.mean_latency_seconds:.4f} s, max {report.max_latency_seconds:.4f} s",
        "",
        "## Metrics",
        "",
        "| metric | value | target | status | definition |",
        "| --- | --- | --- | --- | --- |",
    ]
    for metric in report.metrics:
        target = "-" if metric.target is None else f"{metric.target:g}"
        lines.append(
            f"| {metric.name} | {metric.value:.4f} | {target} | {status(metric.passed)} | {metric.definition} |"
        )
    lines += [
        "",
        "## Confusion (expected -> predicted)",
        "",
        "| expected | counts |",
        "| --- | --- |",
    ]
    for expected, counts in report.confusion.items():
        detail = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items()))
        lines.append(f"| {expected} | {detail} |")
    lines += [
        "",
        "## Robustness pairs",
        "",
        "| group | cases | labels stable | p_chance monotonic | P_id non-increasing | score non-increasing | detail |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for check in report.robustness:
        lines.append(
            f"| {check.group} | {', '.join(check.candidate_ids)} | {check.label_stable} | "
            f"{check.p_chance_monotonic} | {check.p_id_non_increasing} | "
            f"{check.score_non_increasing} | {check.detail} |"
        )
    lines += [
        "",
        "## Per-case results",
        "",
        "| id | category | expected | predicted | tier | score | comp | P_chance | decision | P_id | correct |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for case in report.cases:
        lines.append(
            "| {cid} | {cat} | {exp} | {pred} | {tier} | {score} | {comp} | {pc} | {dec} | {pid} | {ok} |".format(
                cid=case.candidate_id,
                cat=case.category,
                exp=case.expected_label,
                pred=case.predicted_label,
                tier=case.predicted_tier,
                score="-" if case.score is None else f"{case.score:.1f}",
                comp="-" if case.completeness is None else f"{case.completeness:.2f}",
                pc="-" if case.p_chance is None else f"{case.p_chance:.3f}",
                dec=case.crossmatch_decision,
                pid="-" if case.p_id_best is None else f"{case.p_id_best:.3f}",
                ok="yes" if case.correct else "NO",
            )
        )
    lines += ["", "## Notes", ""] + [f"- {note}" for note in report.notes] + [""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        help="Optional Demo C dataset JSON; defaults to the bundled synthetic fixture.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "benchmarks" / "demo_c",
        help="Directory for evaluation_report.json and evaluation_report.md.",
    )
    args = parser.parse_args()
    repository = (
        FixtureScreeningRepository.from_path(args.dataset)
        if args.dataset
        else FixtureScreeningRepository.bundled()
    )
    report = evaluate_dataset(repository, ScreeningService(repository))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "evaluation_report.json"
    md_path = args.output_dir / "evaluation_report.md"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    md_path.write_text(_markdown(report), encoding="utf-8")
    for metric in report.metrics:
        state = "PASS" if metric.passed else "FAIL"
        print(f"{state} {metric.name}: {metric.value:.4f} (target {metric.target})")
    print(f"saved {json_path}")
    print(f"saved {md_path}")
    if not all(metric.passed for metric in report.metrics):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
