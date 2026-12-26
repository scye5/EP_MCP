"""Run Demo C through the MCP tool and write an expected-vs-predicted comparison.

The pipeline is invoked through a real MCP client session
(``screen_ep_candidates``) in the bundled fixture mode. The report joins the
MCP ranking rows and dossier details with the dataset's expected labels and
expected counterparts. Real-source rows at the end are documentation-level
checks from ``docs/demo_c-real-validation-cn.md``; the row-by-row recomputation
on the raw WXT source table lives in ``examples/demo_c_real_comparison.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server
from ep_mcp.services.screening import FixtureScreeningRepository

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "demo_c"

CATEGORY_ORDER = (
    "known_xrb",
    "known_cv",
    "negative_agn",
    "negative_flare",
    "negative_grb",
    "boundary",
    "robustness",
)

REAL_SOURCES: list[dict[str, str]] = [
    {
        "source": "AT 2019wey",
        "kind": "XRB 正样本（LMXB，黑洞候选）",
        "literature": (
            "Yao et al. 2021, ApJ 920, 120/121：银河系 LMXB，硬态 Γ≈1.8，"
            "伴星 P≲16 h、<1 M☉"
        ),
        "ep_table": (
            "本地 WXT 源表 19 条检测（19 个 obs_id）；pos_err 1.98–2.43′；"
            "flux 1.64e-10–4.06e-10 erg/cm²/s；significance 9–33；"
            "tags=known_source；category/classification=XRB/LMXB"
        ),
        "demo_c": (
            "规则 0.2 下须匹配判定 reliable_unique 才触发 S1 known-XRB；"
            "示意密度 100 deg⁻² 时 19 行均为 p_chance_too_high 或 ambiguous → insufficient；"
            "盲筛缺硬度/光变/光谱 → insufficient；confidence=null → insufficient"
        ),
    },
    {
        "source": "X Persei / X Per",
        "kind": "XRB 正样本（HMXB，Be/中子星持续脉冲星）",
        "literature": (
            "La Palombara & Mereghetti 2007, A&A 474, 137；Reig 2011, Ap&SS 332, 1："
            "Be/X 双星，脉冲周期约 837–839 s，轨道约 250 d，L_X≈10^35 erg/s"
        ),
        "ep_table": (
            "本地 WXT 源表 19 条检测（19 个 obs_id）；pos_err 2.32–3.04′；"
            "flux 1.66e-11–7.21e-11 erg/cm²/s；significance 5.6–13.6；"
            "in_outburst 仅 1/19 为 True；tags=known_source；"
            "category/classification=XRB/HMXB"
        ),
        "demo_c": (
            "规则 0.2 下须匹配判定 reliable_unique 才触发 S1 known-XRB；"
            "示意密度 100 deg⁻² 时 19 行均为 p_chance_too_high → insufficient；"
            "盲筛同 AT 2019wey；confidence=null → insufficient"
        ),
    },
    {
        "source": "EP240309a / EP J115415.8−501810",
        "kind": "CV 正样本（中极激变变星）",
        "literature": (
            "Xiao et al. 2025, A&A 701, A19；Potter et al. 2024, MNRAS 532, L21："
            "EP/WXT 发现，白矮星自转 238.2 s（光学）/231 s（FXT），轨道约 3.76 h，"
            "Gaia 距离 309.5 pc，0.3–10 keV 光度约 2e32 erg/s"
        ),
        "ep_table": (
            "不在本地 2026-11-16 至 11-18 WXT 源表内（事件发生于 2024-03-09）；"
            "原始 WXT/FXT 产品仍在保护期"
        ),
        "demo_c": (
            "对应体 SIMBAD 为中极激变变星；规则 0.2 下示意密度 100 deg⁻² 时"
            " p_chance_too_high → insufficient；若得到 reliable_unique 则 S1 known-CV；"
            "无本地行可入库，当前只能作文献级对照"
        ),
    },
]


def _fmt(value: float | None, digits: int = 3) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


async def _run_mcp() -> tuple[dict[str, Any], dict[str, Any]]:
    async with (
        open_server(ServerConfig()) as server,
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
    return body, stored


def build_comparison(body: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    repository = FixtureScreeningRepository.bundled()
    cases = {
        case.candidate.candidate_id: case for case in repository.dataset.cases
    }
    rows = {row["candidate_id"]: row for row in body["result"]["rows"]}
    dossiers = {
        dossier["candidate"]["candidate_id"]: dossier
        for dossier in stored["dossiers"]
    }

    per_case: list[dict[str, Any]] = []
    for candidate_id, case in cases.items():
        row = rows[candidate_id]
        dossier = dossiers[candidate_id]
        expectation = case.evaluation
        predicted_label = row["label"]
        expected_label = expectation.expected_label
        expected_cp = expectation.expected_counterpart_entry_id
        matched_cp = dossier["verdict"]["matched_entry_id"]
        if expected_cp is None:
            counterpart_match: bool | None = None
        else:
            counterpart_match = matched_cp == expected_cp
        per_case.append(
            {
                "candidate_id": candidate_id,
                "name": row.get("name"),
                "category": expectation.category,
                "expected_label": expected_label,
                "predicted_label": predicted_label,
                "label_match": predicted_label == expected_label,
                "expected_counterpart": expected_cp,
                "matched_entry": matched_cp,
                "counterpart_match": counterpart_match,
                "crossmatch_decision": dossier["crossmatch"]["decision"],
                "p_chance": dossier["crossmatch"]["p_chance"],
                "p_id_best": dossier["crossmatch"]["p_id_best"],
                "score": row["score"],
                "completeness": row["completeness"],
                "rank_score": row["rank_score"],
                "tier": row["tier"],
                "recommended_action": row["recommended_action"],
                "rank": row["rank"],
                "missing_count": row["missing_count"],
                "key_evidence": row["key_evidence"],
                "reverse_evidence": row["reverse_evidence"],
            }
        )

    category_summary: list[dict[str, Any]] = []
    for category in CATEGORY_ORDER:
        items = [item for item in per_case if item["category"] == category]
        if not items:
            continue
        expected_map: dict[str, int] = {}
        predicted_map: dict[str, int] = {}
        for item in items:
            expected_map[item["expected_label"]] = (
                expected_map.get(item["expected_label"], 0) + 1
            )
            predicted_map[item["predicted_label"]] = (
                predicted_map.get(item["predicted_label"], 0) + 1
            )
        category_summary.append(
            {
                "category": category,
                "n": len(items),
                "expected": expected_map,
                "predicted": predicted_map,
                "correct": sum(item["label_match"] for item in items),
            }
        )

    groups: dict[str, list[str]] = {}
    for candidate_id, case in cases.items():
        group = case.evaluation.robustness_group
        if group:
            groups.setdefault(group, []).append(candidate_id)
    robustness: list[dict[str, Any]] = []
    for group, ids in groups.items():
        items = sorted(
            (next(item for item in per_case if item["candidate_id"] == cid) for cid in ids),
            key=lambda item: item["candidate_id"],
        )
        robustness.append(
            {
                "group": group,
                "candidate_ids": [item["candidate_id"] for item in items],
                "labels": [item["predicted_label"] for item in items],
                "p_chance": [item["p_chance"] for item in items],
                "p_id_best": [item["p_id_best"] for item in items],
                "score": [item["score"] for item in items],
                "label_stable": len({item["predicted_label"] for item in items}) == 1,
                "p_chance_non_decreasing": _monotonic(
                    [item["p_chance"] for item in items], "increase"
                ),
                "p_id_non_increasing": _monotonic(
                    [item["p_id_best"] for item in items], "decrease"
                ),
                "score_non_increasing": _monotonic(
                    [item["score"] for item in items], "decrease"
                ),
            }
        )

    ranks = [
        {
            "rank": row["rank"],
            "candidate_id": row["candidate_id"],
            "label": row["label"],
            "tier": row["tier"],
            "score": row["score"],
            "rank_score": row["rank_score"],
        }
        for row in body["result"]["rows"][:5]
    ]

    return {
        "demo": "demo-c-comparison",
        "via": "MCP screen_ep_candidates (fixture mode, in-memory session)",
        "dataset_id": body["result"]["dataset_id"],
        "rules_version": body["result"]["rules_version"],
        "synthetic": body["result"]["synthetic"],
        "total": len(per_case),
        "label_correct": sum(item["label_match"] for item in per_case),
        "counterpart_checked": sum(
            item["counterpart_match"] is not None for item in per_case
        ),
        "counterpart_correct": sum(
            item["counterpart_match"] is True for item in per_case
        ),
        "label_counts": body["result"]["label_counts"],
        "top_ranked": ranks,
        "category_summary": category_summary,
        "robustness_pairs": robustness,
        "cases": per_case,
        "real_source_comparisons": REAL_SOURCES,
        "notes": [
            "30 条案例均为 WXT-only 合成夹具，标签与得分只验证实现与规则自洽，不代表真实 EP 数据上的准确率。",
            "三个真实源对照来自 docs/demo_c-real-validation-cn.md 的文档级核对；真实 WXT 源表的逐条重算另见 real_comparison_report.md（examples/demo_c_real_comparison.py 生成，confidence 仍为未定）。",
            "原始 WXT 源表行在 confidence=null 时会给出 confidence_undetermined 并判 insufficient，这是 EPSC 确认包含概率前的预期行为。",
        ],
    }


def _monotonic(values: list[float | None], direction: str) -> bool:
    if any(value is None for value in values):
        return False
    numbers = [float(value) for value in values if value is not None]
    if direction == "increase":
        return all(a <= b + 1e-12 for a, b in zip(numbers, numbers[1:]))
    return all(a >= b - 1e-12 for a, b in zip(numbers, numbers[1:]))


def _markdown(comparison: dict[str, Any]) -> str:
    lines = [
        "# Demo C 对照结果",
        "",
        f"- 数据：`{comparison['dataset_id']}`（synthetic={comparison['synthetic']}），规则版本 `{comparison['rules_version']}`",
        f"- 入口：{comparison['via']}",
        f"- 标签一致：{comparison['label_correct']}/{comparison['total']}；"
        f"对应体一致：{comparison['counterpart_correct']}/{comparison['counterpart_checked']}（仅统计有期望对应体的案例）",
        "",
        "## 1. 30 条逐条对照",
        "",
        "| rank | id | 类别 | 预期标签 | 实际标签 | 一致 | 预期对应体 | 匹配对应体 | 匹配判定 | P_chance | P_id | 得分 | 档位 | 动作 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in comparison["cases"]:
        lines.append(
            "| {rank} | {cid} | {cat} | {exp} | {pred} | {ok} | {ecp} | {mcp} | {dec} | {pc} | {pid} | {score} | {tier} | {action} |".format(
                rank=item["rank"],
                cid=item["candidate_id"],
                cat=item["category"],
                exp=item["expected_label"],
                pred=item["predicted_label"],
                ok="是" if item["label_match"] else "否",
                ecp=item["expected_counterpart"] or "-",
                mcp=item["matched_entry"] or "-",
                dec=item["crossmatch_decision"],
                pc=_fmt(item["p_chance"]),
                pid=_fmt(item["p_id_best"]),
                score=_fmt(item["score"], 1),
                tier=item["tier"],
                action=item["recommended_action"],
            )
        )

    lines += [
        "",
        "## 2. 按类别汇总",
        "",
        "| 类别 | 案例数 | 预期标签分布 | 实际标签分布 | 一致 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in comparison["category_summary"]:
        exp = ", ".join(f"{key}×{value}" for key, value in sorted(row["expected"].items()))
        pred = ", ".join(f"{key}×{value}" for key, value in sorted(row["predicted"].items()))
        lines.append(
            f"| {row['category']} | {row['n']} | {exp} | {pred} | {row['correct']}/{row['n']} |"
        )

    lines += [
        "",
        "## 3. 排序前 5（rank_score）",
        "",
        "| rank | id | 标签 | 档位 | 得分 | rank_score |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in comparison["top_ranked"]:
        lines.append(
            f"| {item['rank']} | {item['candidate_id']} | {item['label']} | "
            f"{item['tier']} | {_fmt(item['score'], 1)} | {_fmt(item['rank_score'], 2)} |"
        )

    lines += [
        "",
        "## 4. 定位半径鲁棒性对",
        "",
        "| 组 | 案例 | 标签 | P_chance | P_id | 得分 | 标签稳定 | P_chance 不降 | P_id 不升 | 得分不升 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for pair in comparison["robustness_pairs"]:
        lines.append(
            "| {group} | {ids} | {labels} | {pc} | {pid} | {score} | {ls} | {pcn} | {pidn} | {sn} |".format(
                group=pair["group"],
                ids=", ".join(pair["candidate_ids"]),
                labels=", ".join(pair["labels"]),
                pc=" → ".join(_fmt(v) for v in pair["p_chance"]),
                pid=" → ".join(_fmt(v) for v in pair["p_id_best"]),
                score=" → ".join(_fmt(v, 1) for v in pair["score"]),
                ls="是" if pair["label_stable"] else "否",
                pcn="是" if pair["p_chance_non_decreasing"] else "否",
                pidn="是" if pair["p_id_non_increasing"] else "否",
                sn="是" if pair["score_non_increasing"] else "否",
            )
        )

    lines += [
        "",
        "## 5. 三个真实测试源对照（文献判决 vs 本地 WXT 表 vs Demo C 口径）",
        "",
        "> 本节来自 `docs/demo_c-real-validation-cn.md` 的文档级核对；真实 WXT 源表的逐条重算见 `real_comparison_report.md`（`examples/demo_c_real_comparison.py` 生成），其 `confidence` 仍为未定。",
        "",
        "| 源 | 类型 | 文献判决 | 本地 WXT 表数据 | Demo C 口径 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for source in comparison["real_source_comparisons"]:
        lines.append(
            f"| {source['source']} | {source['kind']} | {source['literature']} | "
            f"{source['ep_table']} | {source['demo_c']} |"
        )

    lines += ["", "## 6. 说明", ""]
    lines += [f"- {note}" for note in comparison["notes"]]
    lines.append("")
    return "\n".join(lines)


async def _build() -> dict[str, Any]:
    body, stored = await _run_mcp()
    return build_comparison(body, stored)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for comparison_report.json and comparison_report.md.",
    )
    args = parser.parse_args()
    comparison = asyncio.run(_build())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "comparison_report.json"
    md_path = args.output_dir / "comparison_report.md"
    json_path.write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(comparison), encoding="utf-8")
    print(
        f"label match: {comparison['label_correct']}/{comparison['total']}; "
        f"counterpart match: {comparison['counterpart_correct']}/{comparison['counterpart_checked']}"
    )
    print(f"saved {json_path}")
    print(f"saved {md_path}")


if __name__ == "__main__":
    main()
