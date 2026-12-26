"""Run Demo C on the real EP WXT source-table CSV through MCP.

The CSV is not bundled with the repository: pass its path with ``--csv``. Two
screening views are produced from the same 1006 ``type=source`` rows:

* ``as_reported`` — keeps the table's reference counterpart, SIMBAD columns and
  ``stellar_flare`` tag, but every row keeps ``confidence=null`` because the
  table's ``pos_err`` has no stated containment probability.
* ``blind`` — strips known-source labels, SIMBAD classification, reference
  counterpart coordinates and flare tags; only position, ``pos_err``, flux,
  significance and time remain.

Both views are invoked through a real in-memory MCP client session calling
``screen_ep_candidates``.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from demo_c_wxt_support import (
    VERIFY_SOURCES,
    build_dataset,
    load_csv_rows,
    parse_tags,
    source_table_summary,
    table_expectation,
)
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.config import ServerConfig
from ep_mcp.models.screening import ScreeningDataset
from ep_mcp.server import open_server
from ep_mcp.services.screening import FixtureScreeningRepository

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "demo_c"
TYPED_LABELS = ("XRB-like", "CV-like", "ambiguous-type", "known-XRB", "known-CV")
CSV_COLUMNS = (
    "candidate_id",
    "obs_id",
    "ra",
    "dec",
    "pos_err_arcmin",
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


async def _run_mode(dataset: ScreeningDataset) -> dict[str, Any]:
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
        stored = json.loads(resource.text)
    return stored


def _summarize_mode(
    stored: dict[str, Any],
    rows_by_id: dict[str, dict[str, str]],
) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    dossiers = {
        dossier["candidate"]["candidate_id"]: dossier
        for dossier in stored["dossiers"]
    }
    labels = {
        candidate_id: dossier["verdict"]["label"]
        for candidate_id, dossier in dossiers.items()
    }
    decision_by_id = {
        candidate_id: dossier["crossmatch"]["decision"]
        for candidate_id, dossier in dossiers.items()
    }
    decisions = Counter(decision_by_id.values())
    hard_rules = Counter(
        dossier["verdict"]["hard_rule_id"] or "none"
        for dossier in dossiers.values()
    )
    confidence_blocked = sum(
        1
        for dossier in dossiers.values()
        if dossier["crossmatch"]["decision"] == "confidence_undetermined"
    )

    group_labels = {
        "xrb_table": "源表 category=XRB",
        "cv_table": "源表 category=CV",
        "agn_table": "源表 category=AGN",
        "flare_tag": "源表 tags 含 stellar_flare",
        "no_type_expectation": "源表无类型标签（Star/SNR/Cluster/... 非耀发）",
    }
    groups: dict[str, dict[str, Any]] = {}
    for candidate_id, row in rows_by_id.items():
        kind, expected = table_expectation(row, parse_tags(row["tags"]))
        group = groups.setdefault(
            kind,
            {
                "group": kind,
                "description": group_labels[kind],
                "expected_label": expected,
                "n": 0,
                "predicted": {},
                "matched": 0,
            },
        )
        predicted = labels[candidate_id]
        group["n"] += 1
        group["predicted"][predicted] = group["predicted"].get(predicted, 0) + 1
        if expected is not None and predicted == expected:
            group["matched"] += 1
    order = (
        "xrb_table",
        "cv_table",
        "agn_table",
        "flare_tag",
        "no_type_expectation",
    )
    expectation_groups = []
    for key in order:
        if key not in groups:
            continue
        group = groups[key]
        group["predicted"] = dict(sorted(group["predicted"].items()))
        expectation_groups.append(group)
    checked = sum(g["n"] for g in expectation_groups if g["expected_label"] is not None)
    matched = sum(g["matched"] for g in expectation_groups if g["expected_label"] is not None)
    typed = {label: count for label, count in stored["report"]["label_counts"].items() if label in TYPED_LABELS}
    summary = {
        "dataset_id": stored["report"]["dataset_id"],
        "rules_version": stored["report"]["rules_version"],
        "synthetic": stored["report"]["synthetic"],
        "total": stored["report"]["total_candidates"],
        "returned": stored["report"]["returned"],
        "label_counts": dict(sorted(stored["report"]["label_counts"].items())),
        "crossmatch_decision_counts": dict(sorted(decisions.items())),
        "hard_rule_counts": dict(sorted(hard_rules.items())),
        "confidence_undetermined_rows": confidence_blocked,
        "expected_checked": checked,
        "expected_matched": matched,
        "expectation_groups": expectation_groups,
        "typed_label_count": sum(typed.values()),
        "typed_label_counts": dict(sorted(typed.items())),
    }
    return summary, labels, decision_by_id


def _verification_sources(
    source_rows: list[dict[str, str]],
    mode_labels: dict[str, dict[str, str]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in VERIFY_SOURCES:
        selected = [
            row for row in source_rows if row["simbad_name"].strip() == name
        ]
        entry: dict[str, Any] = {"name": name, "in_table": bool(selected), "rows": len(selected)}
        if not selected:
            entry["note"] = (
                "不在本地 2026-11-16 至 11-19 WXT 源表内；仅保留文献级对照。"
            )
            out.append(entry)
            continue
        pos_err = [float(row["pos_err"]) for row in selected]
        flux = [float(row["flux"]) for row in selected]
        significance = [float(row["significance"]) for row in selected]
        entry.update(
            {
                "obs_ids": len({row["obs_id"] for row in selected}),
                "pos_err_arcmin_range": [round(min(pos_err), 3), round(max(pos_err), 3)],
                "flux_erg_cm2_s_range": [min(flux), max(flux)],
                "significance_range": [
                    round(min(significance), 3),
                    round(max(significance), 3),
                ],
                "categories": sorted({row["category"] for row in selected}),
                "classifications": sorted(
                    {row["classification"] for row in selected}
                ),
                "tags": sorted(
                    {"|".join(parse_tags(row["tags"])) for row in selected}
                ),
                "as_reported_label_counts": dict(
                    sorted(
                        Counter(
                            mode_labels["as_reported"][row["src_name"].strip()]
                            for row in selected
                        ).items()
                    )
                ),
                "blind_label_counts": dict(
                    sorted(
                        Counter(
                            mode_labels["blind"][row["src_name"].strip()]
                            for row in selected
                        ).items()
                    )
                ),
            }
        )
        if name == "EP240309a":
            entry["note"] = "本地源表不含该源；仅保留文献级对照。"
        out.append(entry)
    return out


def _markdown(report: dict[str, Any]) -> str:
    table = report["source_table"]
    modes = report["modes"]
    lines = [
        "# Demo C 真实 WXT 源表对照结果",
        "",
        f"- 源表：`{table['file_name']}`（总 {table['total_rows']} 行；"
        f"type=source {table['source_rows']} 行，{table['obs_id_count']} 个 obs_id）",
        f"- 规则版本：`{report['rules_version']}`；数据：`synthetic=false`",
        f"- 入口：{report['via']}",
        "- 关键口径：`pos_err` 为角分、源表未注明包含概率，所有行 `confidence=null`；"
        "局地源密度不在表内，`local_density_per_deg2=null`；源表无硬度、数值光变与光谱。",
        "",
        "## 1. 源表概览",
        "",
        "| 项目 | 数量 |",
        "| --- | --- |",
        f"| 总行数 | {table['total_rows']} |",
    ]
    for kind, count in sorted(table["type_counts"].items()):
        lines.append(f"| type={kind} | {count} |")
    lines += [
        f"| type=source 去重 src_name | {table['unique_src_name']} |",
        f"| type=source 唯一 obs_id | {table['obs_id_count']} |",
        f"| tags 含 known_source | {table['known_source_rows']} |",
        f"| tags 含 stellar_flare | {table['stellar_flare_rows']} |",
        f"| pos_err（角分）最小 / 中位 / 最大 | "
        f"{table['pos_err_arcmin']['min']} / {table['pos_err_arcmin']['median']} / "
        f"{table['pos_err_arcmin']['max']} |",
        "",
        "### category 分布（type=source）",
        "",
        "| category | 行数 |",
        "| --- | --- |",
    ]
    for category, count in table["category_counts"].items():
        lines.append(f"| {category or '(空)'} | {count} |")
    lines += [
        "",
        "### XRB / CV / AGN 参考对应体覆盖",
        "",
        "| category | 行数 | 唯一 SIMBAD 名 | 有参考位置 r_ra/r_dec | 含 stellar_flare 标签 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key, label in (("xrb", "XRB"), ("cv", "CV"), ("agn", "AGN")):
        item = table[key]
        lines.append(
            f"| {label} | {item['rows']} | {item['unique_simbad_names']} | "
            f"{item['with_reference_position']} | {item['with_stellar_flare_tag']} |"
        )

    for mode_key, title in (
        ("as_reported", "2. 模式 A：按源表原样入库（保留参考对应体、SIMBAD 分类与耀发标签）"),
        ("blind", "3. 模式 B：盲筛（剥去已知标签、分类与对应体，只留位置/误差/通量/显著性/时间）"),
    ):
        mode = modes[mode_key]
        lines += [
            "",
            f"## {title}",
            "",
            f"数据集 `{mode['dataset_id']}`，共 {mode['total']} 行。",
            "",
            "| 标签 | 行数 |",
            "| --- | --- |",
        ]
        for label, count in mode["label_counts"].items():
            lines.append(f"| {label} | {count} |")
        lines += [
            "",
            f"匹配判定分布：{', '.join(f'{k}×{v}' for k, v in mode['crossmatch_decision_counts'].items())}；"
            f"硬规则命中：{', '.join(f'{k}×{v}' for k, v in mode['hard_rule_counts'].items())}。",
            "",
            "| 源表分组 | 行数 | 源表期望标签 | 实际标签分布 | 期望命中 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for group in mode["expectation_groups"]:
            predicted = ", ".join(
                f"{key}×{value}" for key, value in group["predicted"].items()
            )
            expected = group["expected_label"] or "无（不参与打分）"
            hit = (
                f"{group['matched']}/{group['n']}"
                if group["expected_label"] is not None
                else "-"
            )
            lines.append(
                f"| {group['description']} | {group['n']} | {expected} | {predicted} | {hit} |"
            )
        lines += [
            "",
            f"有源表期望的 {mode['expected_checked']} 行中命中 {mode['expected_matched']} 行；"
            f"给出 XRB-like/CV-like/ambiguous-type/known-* 的行共 {mode['typed_label_count']} 行"
            f"（{', '.join(f'{k}×{v}' for k, v in mode['typed_label_counts'].items()) or '无'}）。",
        ]

    lines += [
        "",
        "## 4. 三个文献验证源在真实表内的重算结果",
        "",
        "| 源 | 表内行数 | obs 数 | pos_err（′） | flux（erg/cm²/s） | 显著性 | category/classification | 原样模式标签 | 盲筛标签 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in report["verification_sources"]:
        if not item["in_table"]:
            lines.append(
                f"| {item['name']} | 0 | - | - | - | - | - | - | - |"
            )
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
                ),
                blind=", ".join(
                    f"{k}×{v}" for k, v in item["blind_label_counts"].items()
                ),
            )
        )

    lines += ["", "## 5. 结论", ""]
    lines += [f"- {note}" for note in report["conclusions"]]
    lines += ["", "## 6. 口径与限制", ""]
    lines += [f"- {item}" for item in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


def _write_rows_csv(
    path: Path,
    source_rows: list[dict[str, str]],
    labels: dict[str, dict[str, str]],
    decisions: dict[str, dict[str, str]],
    hard_rules: dict[str, dict[str, str | None]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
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


async def _build(csv_path: Path) -> dict[str, Any]:
    rows, source_rows = load_csv_rows(csv_path)
    rows_by_id = {row["src_name"].strip(): row for row in source_rows}

    mode_summaries: dict[str, Any] = {}
    mode_labels: dict[str, dict[str, str]] = {}
    mode_decisions: dict[str, dict[str, str]] = {}
    mode_hard_rules: dict[str, dict[str, str | None]] = {}
    for mode_key, blind in (("as_reported", False), ("blind", True)):
        stored = await _run_mode(build_dataset(source_rows, blind=blind))
        summary, labels, decisions = _summarize_mode(stored, rows_by_id)
        mode_summaries[mode_key] = summary
        mode_labels[mode_key] = labels
        mode_decisions[mode_key] = decisions
        mode_hard_rules[mode_key] = {
            dossier["candidate"]["candidate_id"]: dossier["verdict"]["hard_rule_id"]
            for dossier in stored["dossiers"]
        }

    report = {
        "demo": "demo-c-real-comparison",
        "via": "MCP screen_ep_candidates (in-memory session, custom real-data repository)",
        "rules_version": mode_summaries["as_reported"]["rules_version"],
        "source_table": source_table_summary(rows, source_rows, csv_path.name),
        "modes": mode_summaries,
        "verification_sources": _verification_sources(source_rows, mode_labels),
        "conclusions": [
            "真实表 1006 条 type=source 在 confidence=null 下全部进入 confidence_undetermined："
            "匹配层不换算 σ、不算 P_chance/P_id，也不做对应体匹配。",
            "规则 0.2 要求 S1-S3 仅在匹配判定为 reliable_unique 时触发；confidence=null 时"
            "匹配判定为 confidence_undetermined，因此 187 条 stellar_flare 与 140 条 XRB、"
            "14 条 CV、222 条 AGN 均无法进入硬规则，模式 A 1006 行全部 insufficient。"
            "（规则 0.1 时 S3 不检查匹配质量，曾把 187 条 stellar_flare 判为 excluded-flare。）",
            "模式 B 盲筛 1006 行全部 insufficient，XRB-like/CV-like/ambiguous-type/known-* "
            "均为 0，未出现任何类型假阳性。",
            "当前瓶颈：confidence=0.90 已由 EPSC 确认，但参考对应体只有位置与分类、没有 Gaia 星等，"
            "无法计算 LR 与 P_id，补值视图（filled_comparison_report）中也没有任何一行达到 "
            "reliable_unique；叠加实测局地密度、硬度/光变/光谱缺失，Demo C 对真实行保持"
            "全 insufficient 的拒判。",
        ],
        "limitations": [
            "源表按 type=source 取 1006 行（60 个 obs_id），cosmic_ray/arm/no_match 230 行不进入筛选。",
            "pos_err（角分）×60 转为 radius_arcsec；confidence 一律 null，不采用 0.9 默认值。",
            "局地源密度不在表内，local_density_per_deg2 置 null；将来填写 confidence 时必须补实测密度。",
            "xray 仅 flux，无 hardness_ratio、duration_ks、flickering 与光谱；"
            "参考对应体仅由 r_ra/r_dec 与 simbad_name/category/classification 组成，未重新查询外部档案。",
            "源表期望标签由 category/classification/tags 推出，不是本机独立认证的专家真值；"
            "盲筛已剥离这些字段。",
            "原始 CSV 不入库；脚本通过 --csv 读取，逐行明细写入 real_comparison_rows.csv。",
        ],
    }
    return report, source_rows, mode_labels, mode_decisions, mode_hard_rules


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--csv",
        type=Path,
        required=True,
        help="Path to wxt_so_*.csv exported from the EP data centre.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for real_comparison_report.{json,md} and rows CSV.",
    )
    args = parser.parse_args()
    report, source_rows, labels, decisions, hard_rules = asyncio.run(
        _build(args.csv)
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "real_comparison_report.json"
    md_path = args.output_dir / "real_comparison_report.md"
    rows_path = args.output_dir / "real_comparison_rows.csv"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    _write_rows_csv(
        rows_path, source_rows, labels, decisions, hard_rules
    )
    as_reported = report["modes"]["as_reported"]
    blind = report["modes"]["blind"]
    print(
        f"as_reported: {as_reported['label_counts']}; "
        f"expected {as_reported['expected_matched']}/{as_reported['expected_checked']}"
    )
    print(
        f"blind: {blind['label_counts']}; typed labels {blind['typed_label_count']}"
    )
    print(f"saved {json_path}")
    print(f"saved {md_path}")
    print(f"saved {rows_path}")


if __name__ == "__main__":
    main()
