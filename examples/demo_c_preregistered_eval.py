"""Pre-registered evaluation of Demo C on a real WXT table once inputs are fixed.

Inputs required before running:

* ``--csv``: EP WXT source table (``type=source`` rows are screened);
* ``--truth-table``: independent truth CSV with columns ``candidate_id``,
  ``truth_type`` (XRB, CV, AGN, flare, other), optional ``source_key`` and
  ``truth_basis``. Truth must come from SIMBAD/literature review, never from the
  source table's own category fields;
* ``--confidence`` and ``--density``: the EPSC-confirmed containment
  probability of ``pos_err`` and the measured local source density. Both are
  required and never defaulted.

The script runs ``screen_ep_candidates`` through an in-memory MCP session and
reports row-level and source-level metrics with Wilson 95% intervals,
confusion matrices, coverage/abstention and precision@k. Definitions follow
``docs/demo_c-preregistration-cn.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from demo_c_wxt_support import build_dataset, load_csv_rows
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.config import ServerConfig
from ep_mcp.models.screening import ScreeningDataset
from ep_mcp.server import open_server
from ep_mcp.services.rule_engine import load_rules
from ep_mcp.services.screening import FixtureScreeningRepository
from ep_mcp.services.screening_evaluation import wilson_interval

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "demo_c"
TYPED_LABELS = ("XRB-like", "CV-like", "ambiguous-type", "known-XRB", "known-CV")
PRECISION_K = (10, 20, 50)
TRUTH_TYPE_MAP: dict[str, dict[str, str]] = {
    "xrb": {"blind": "XRB-like", "as_reported": "known-XRB"},
    "cv": {"blind": "CV-like", "as_reported": "known-CV"},
    "agn": {"blind": "excluded-AGN", "as_reported": "excluded-AGN"},
    "flare": {"blind": "excluded-flare", "as_reported": "excluded-flare"},
    "other": {"blind": "insufficient", "as_reported": "insufficient"},
}
POSITIVE_TRUTH = ("xrb", "cv")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_truth_table(
    path: Path, source_ids: set[str], view: str
) -> dict[str, dict[str, str]]:
    truth: dict[str, dict[str, str]] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("truth table has no header")
        for field in ("candidate_id", "truth_type"):
            if field not in reader.fieldnames:
                raise ValueError(f"truth table missing column: {field}")
        for row in reader:
            cid = (row.get("candidate_id") or "").strip()
            if not cid:
                raise ValueError("truth table row has empty candidate_id")
            if cid not in source_ids:
                raise ValueError(f"truth table candidate_id not in source table: {cid}")
            if cid in truth:
                raise ValueError(f"duplicate candidate_id in truth table: {cid}")
            truth_type = (row.get("truth_type") or "").strip().lower()
            if truth_type not in TRUTH_TYPE_MAP:
                raise ValueError(
                    f"unsupported truth_type {truth_type!r} for {cid}; "
                    f"expected one of {sorted(TRUTH_TYPE_MAP)}"
                )
            truth[cid] = {
                "source_key": (row.get("source_key") or "").strip() or cid,
                "truth_type": truth_type,
                "truth_label": TRUTH_TYPE_MAP[truth_type][view],
                "truth_basis": (row.get("truth_basis") or "").strip(),
            }
    return truth


async def _run_mcp(dataset: ScreeningDataset) -> dict[str, dict[str, Any]]:
    repository = FixtureScreeningRepository(dataset)
    async with (
        open_server(ServerConfig(), screening_repository=repository) as server,
        create_connected_server_and_client_session(server) as client,
    ):
        reply = await client.call_tool("screen_ep_candidates", {})
        if reply.isError or reply.structuredContent is None:
            raise RuntimeError("screen_ep_candidates failed through MCP")
        body = reply.structuredContent
        if body["status"] != "ok":
            raise RuntimeError(f"screen_ep_candidates status={body['status']}")
        (resource,) = (
            await client.read_resource(AnyUrl(body["details"]["uri"]))
        ).contents
        stored = json.loads(getattr(resource, "text", ""))
    predictions: dict[str, dict[str, Any]] = {}
    for dossier in stored["dossiers"]:
        cid = dossier["candidate"]["candidate_id"]
        verdict = dossier["verdict"]
        predictions[cid] = {
            "label": verdict["label"],
            "rank": verdict.get("rank"),
            "rank_score": verdict.get("rank_score"),
            "score": verdict.get("score"),
            "decision": dossier["crossmatch"]["decision"],
        }
    return predictions


def _rounded_ci(successes: int, trials: int) -> list[float] | None:
    interval = wilson_interval(successes, trials)
    if interval is None:
        return None
    return [round(interval[0], 4), round(interval[1], 4)]


def _classification_block(
    keys: list[str],
    truth_labels: dict[str, str],
    predicted: dict[str, str],
) -> dict[str, Any]:
    classes = sorted(
        set(truth_labels[key] for key in keys)
        | set(predicted[key] for key in keys)
    )
    confusion = {t: {p: 0 for p in classes} for t in classes}
    for key in keys:
        confusion[truth_labels[key]][predicted[key]] += 1
    correct = sum(1 for key in keys if truth_labels[key] == predicted[key])
    total = len(keys)
    per_class: dict[str, Any] = {}
    for label in classes:
        tp = sum(
            1
            for key in keys
            if truth_labels[key] == label and predicted[key] == label
        )
        fp = sum(
            1
            for key in keys
            if truth_labels[key] != label and predicted[key] == label
        )
        fn = sum(
            1
            for key in keys
            if truth_labels[key] == label and predicted[key] != label
        )
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        f1: float | None
        if precision is None or recall is None:
            f1 = None
        elif precision + recall == 0:
            f1 = 0.0
        else:
            f1 = 2 * precision * recall / (precision + recall)
        per_class[label] = {
            "support": tp + fn,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": None if precision is None else round(precision, 4),
            "precision_ci": _rounded_ci(tp, tp + fp),
            "recall": None if recall is None else round(recall, 4),
            "recall_ci": _rounded_ci(tp, tp + fn),
            "f1": None if f1 is None else round(f1, 4),
        }
    return {
        "n": total,
        "correct": correct,
        "accuracy": round(correct / total, 4) if total else None,
        "accuracy_ci": _rounded_ci(correct, total),
        "confusion": confusion,
        "per_class": per_class,
    }


def _source_level(
    truth: dict[str, dict[str, str]],
    predictions: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[str], int]:
    groups: dict[str, list[str]] = defaultdict(list)
    for cid, item in truth.items():
        groups[item["source_key"]].append(cid)
    truth_labels: dict[str, str] = {}
    predicted: dict[str, str] = {}
    conflicts: list[str] = []
    for key in sorted(groups):
        cids = sorted(groups[key])
        labels = {truth[cid]["truth_label"] for cid in cids}
        if len(labels) > 1:
            conflicts.append(key)
            continue
        truth_labels[key] = next(iter(labels))
        counts = Counter(predictions[cid]["label"] for cid in cids)
        max_count = max(counts.values())
        tied_labels = {label for label, count in counts.items() if count == max_count}
        candidates = [cid for cid in cids if predictions[cid]["label"] in tied_labels]
        best = sorted(
            candidates,
            key=lambda cid: (
                predictions[cid]["rank_score"] is None,
                -(predictions[cid]["rank_score"] or 0.0),
                cid,
            ),
        )[0]
        predicted[key] = predictions[best]["label"]
    block = _classification_block(sorted(truth_labels), truth_labels, predicted)
    block["sources_checked"] = len(groups)
    block["sources_excluded_for_conflict"] = len(conflicts)
    return block, conflicts, len(truth_labels)


def _precision_at_k(
    source_ids: list[str],
    predictions: dict[str, dict[str, Any]],
    truth: dict[str, dict[str, str]],
) -> list[dict[str, Any]]:
    ordered = sorted(
        source_ids,
        key=lambda cid: (
            predictions[cid]["rank_score"] is None,
            -(predictions[cid]["rank_score"] or 0.0),
            cid,
        ),
    )
    rows: list[dict[str, Any]] = []
    for k in PRECISION_K:
        top = ordered[: min(k, len(ordered))]
        effective = len(top)
        positive = sum(
            1
            for cid in top
            if cid in truth and truth[cid]["truth_type"] in POSITIVE_TRUTH
        )
        typed = [cid for cid in top if predictions[cid]["label"] in TYPED_LABELS]
        typed_correct = sum(
            1
            for cid in typed
            if cid in truth and predictions[cid]["label"] == truth[cid]["truth_label"]
        )
        rows.append(
            {
                "k": k,
                "effective_k": effective,
                "positive_precision": round(positive / effective, 4) if effective else None,
                "typed_rows": len(typed),
                "typed_precision": (
                    round(typed_correct / len(typed), 4) if typed else None
                ),
            }
        )
    return rows


def evaluate(
    csv_path: Path,
    truth_path: Path,
    *,
    view: str,
    confidence: float,
    density: float,
) -> dict[str, Any]:
    rows, source_rows = load_csv_rows(csv_path)
    source_ids = [row["src_name"].strip() for row in source_rows]
    truth = _load_truth_table(truth_path, set(source_ids), view)
    dataset = build_dataset(
        source_rows,
        blind=view == "blind",
        confidence=confidence,
        density_per_deg2=density,
        dataset_id=f"ep-wxt-preregistered-{view}-c{confidence:.2f}-n{density:g}",
    )
    predictions = asyncio.run(_run_mcp(dataset))
    missing = sorted(set(source_ids) - set(predictions))
    if missing:
        raise RuntimeError(f"screen_ep_candidates returned no dossier for {missing[:5]}")

    verified_ids = [cid for cid in source_ids if cid in truth]
    truth_labels = {cid: truth[cid]["truth_label"] for cid in verified_ids}
    predicted_labels = {cid: predictions[cid]["label"] for cid in verified_ids}
    row_block = _classification_block(verified_ids, truth_labels, predicted_labels)
    source_block, conflicts, verified_sources = _source_level(truth, predictions)

    label_counts = Counter(predictions[cid]["label"] for cid in source_ids)
    decision_counts = Counter(predictions[cid]["decision"] for cid in source_ids)
    typed_count = sum(
        1 for cid in source_ids if predictions[cid]["label"] in TYPED_LABELS
    )
    truth_class_counts = Counter(item["truth_label"] for item in truth.values())
    n_verified = len(verified_ids)
    always_insufficient = (
        sum(1 for cid in verified_ids if truth_labels[cid] == "insufficient")
        / n_verified
        if n_verified
        else None
    )
    majority = (
        max(truth_class_counts.values()) / n_verified if n_verified else None
    )
    row_block["typed_coverage"] = round(typed_count / len(source_ids), 4)
    row_block["abstention"] = round(label_counts.get("insufficient", 0) / len(source_ids), 4)
    row_block["baselines"] = {
        "always_insufficient_accuracy": (
            None if always_insufficient is None else round(always_insufficient, 4)
        ),
        "majority_class_accuracy": None if majority is None else round(majority, 4),
    }

    rules = load_rules()
    return {
        "demo": "demo-c-preregistered-eval",
        "synthetic": False,
        "view": view,
        "parameters": {"confidence": confidence, "density_per_deg2": density},
        "inputs": {
            "source_csv": {
                "file_name": csv_path.name,
                "sha256": _sha256_file(csv_path),
                "rows": len(rows),
                "source_rows": len(source_rows),
            },
            "truth_table": {
                "file_name": truth_path.name,
                "sha256": _sha256_file(truth_path),
                "rows": len(truth),
            },
            "rules_version": rules.version,
            "mcp_tool": "screen_ep_candidates",
        },
        "mapping_truth_type_to_expected_label": {
            key: value[view] for key, value in TRUTH_TYPE_MAP.items()
        },
        "counts": {
            "source_rows": len(source_ids),
            "verified_rows": n_verified,
            "unverified_rows": len(source_ids) - n_verified,
            "truth_table_rows": len(truth),
            "verified_sources": verified_sources,
            "truth_conflict_sources": conflicts,
        },
        "row_level": row_block,
        "source_level": source_block,
        "precision_at_k": _precision_at_k(source_ids, predictions, truth),
        "predictions_summary": {
            "label_counts": dict(sorted(label_counts.items())),
            "crossmatch_decision_counts": dict(sorted(decision_counts.items())),
        },
        "notes": [
            "指标只在真值表覆盖的 verified 行上计算；未验证行不计入准确率、混淆矩阵与每类 P/R，但计入 typed_coverage 与 abstention 的分母。",
            "行级指标按 source table 行统计，行间不独立；主分析单位是 source_key 级（同一源多行取多数标签，平票取 rank_score 最高行）。",
            "Wilson 95% 区间；source 级真值冲突的源被排除并记录在 counts.truth_conflict_sources。",
            "positive_precision@k 以真值类型 XRB/CV 为相关项，未验证行按不相关计（保守口径）；typed_precision@k 仅在前 k 名中有类型标签的行内计算。",
            "confusion 的行是真值标签、列是预测标签；视角映射见 mapping_truth_type_to_expected_label。",
        ],
    }


def _fmt_ci(ci: list[float] | None) -> str:
    if ci is None:
        return "-"
    return f"{ci[0]:.3f}–{ci[1]:.3f}"


def _fmt_metric(value: float | None) -> str:
    return "-" if value is None else f"{value:.4f}"


def _markdown(report: dict[str, Any]) -> str:
    inputs = report["inputs"]
    counts = report["counts"]
    row = report["row_level"]
    source = report["source_level"]
    params = report["parameters"]
    lines = [
        "# Demo C 预注册评测报告",
        "",
        f"- 视角：`{report['view']}`；`confidence={params['confidence']}`；"
        f"`local_density_per_deg2={params['density_per_deg2']}`；"
        f"规则版本 `{inputs['rules_version']}`",
        f"- 源表：`{inputs['source_csv']['file_name']}`（{inputs['source_csv']['rows']} 行，"
        f"type=source {inputs['source_csv']['source_rows']} 行，SHA256 `{inputs['source_csv']['sha256'][:16]}…`）",
        f"- 真值表：`{inputs['truth_table']['file_name']}`（{inputs['truth_table']['rows']} 行，"
        f"SHA256 `{inputs['truth_table']['sha256'][:16]}…`）",
        f"- 计数：verified 行 {counts['verified_rows']}，未验证行 {counts['unverified_rows']}，"
        f"verified 源 {counts['verified_sources']}，真值冲突源 {len(counts['truth_conflict_sources'])}",
        "",
        "## 1. 真值类型到 Demo C 标签的映射",
        "",
        "| truth_type | 期望标签 |",
        "| --- | --- |",
    ]
    for key, label in report["mapping_truth_type_to_expected_label"].items():
        lines.append(f"| {key} | {label} |")
    lines += [
        "",
        "## 2. 行级与源级总体指标",
        "",
        "| 层级 | n | 正确 | 准确率 | 95% 区间 |",
        "| --- | --- | --- | --- | --- |",
        f"| 行级 | {row['n']} | {row['correct']} | {_fmt_metric(row['accuracy'])} | {_fmt_ci(row['accuracy_ci'])} |",
        f"| 源级 | {source['n']} | {source['correct']} | {_fmt_metric(source['accuracy'])} | {_fmt_ci(source['accuracy_ci'])} |",
        "",
        f"- 覆盖：有类型标签的行占比 {row['typed_coverage']:.4f}（{sum(report['predictions_summary']['label_counts'].get(label, 0) for label in TYPED_LABELS)}/{counts['source_rows']}）；"
        f"拒判（insufficient）占比 {row['abstention']:.4f}",
        f"- 基线（verified 行）：全判 insufficient 准确率 {_fmt_metric(row['baselines']['always_insufficient_accuracy'])}；"
        f"多数类准确率 {_fmt_metric(row['baselines']['majority_class_accuracy'])}",
    ]
    for title, block in (("3. 行级每类指标", row), ("4. 源级每类指标", source)):
        lines += [
            "",
            f"## {title}",
            "",
            "| 真值标签 | support | precision | precision 95% | recall | recall 95% | F1 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for label, item in block["per_class"].items():
            lines.append(
                f"| {label} | {item['support']} | {_fmt_metric(item['precision'])} | "
                f"{_fmt_ci(item['precision_ci'])} | {_fmt_metric(item['recall'])} | "
                f"{_fmt_ci(item['recall_ci'])} | {_fmt_metric(item['f1'])} |"
            )
    lines += [
        "",
        "## 5. 混淆矩阵（行=真值，列=预测）",
        "",
    ]
    classes = sorted(row["confusion"])
    lines.append("| 真值 \\ 预测 | " + " | ".join(classes) + " |")
    lines.append("| --- | " + " | ".join("---" for _ in classes) + " |")
    for truth_label in classes:
        cells = [str(row["confusion"][truth_label][p]) for p in classes]
        lines.append(f"| {truth_label} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## 6. 排序指标 precision@k",
        "",
        "| k | 有效 k | positive_precision@k | 有类型标签行数 | typed_precision@k |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in report["precision_at_k"]:
        lines.append(
            f"| {item['k']} | {item['effective_k']} | "
            f"{_fmt_metric(item['positive_precision'])} | {item['typed_rows']} | "
            f"{_fmt_metric(item['typed_precision'])} |"
        )
    lines += [
        "",
        "## 7. 预测标签与匹配判定分布",
        "",
        f"- 标签：{', '.join(f'{k}×{v}' for k, v in report['predictions_summary']['label_counts'].items())}",
        f"- 匹配判定：{', '.join(f'{k}×{v}' for k, v in report['predictions_summary']['crossmatch_decision_counts'].items())}",
        "",
        "## 8. 说明",
        "",
    ]
    lines += [f"- {note}" for note in report["notes"]]
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--truth-table", type=Path, required=True)
    parser.add_argument("--view", choices=("blind", "as_reported"), default="blind")
    parser.add_argument("--confidence", type=float, required=True)
    parser.add_argument("--density", type=float, required=True)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--prefix", default=None)
    args = parser.parse_args()
    if not 0 < args.confidence < 1:
        raise SystemExit("--confidence must lie strictly between 0 and 1")
    if args.density < 0:
        raise SystemExit("--density must be non-negative")
    prefix = args.prefix or f"preregistered_eval_{args.view}"
    try:
        report = evaluate(
            args.csv,
            args.truth_table,
            view=args.view,
            confidence=args.confidence,
            density=args.density,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / f"{prefix}_report.json"
    md_path = args.output_dir / f"{prefix}_report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    row = report["row_level"]
    source = report["source_level"]
    print(
        f"view={args.view} verified_rows={row['n']} row_accuracy={row['accuracy']} "
        f"verified_sources={source['n']} source_accuracy={source['accuracy']}"
    )
    print(f"saved {json_path}")
    print(f"saved {md_path}")


if __name__ == "__main__":
    main()
