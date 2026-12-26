"""Three-source validation of Demo C on literature-established EP sources.

The three sources follow section 4 of ``docs/demo_c-real-validation-cn.md``:

* AT 2019wey — LMXB (black-hole candidate), 19 rows in the local WXT table.
* X Per (X Persei) — persistent Be/neutron-star HMXB, 19 rows in the table.
* EP240309a / EP J115415.8-501810 — intermediate polar (CV), NOT in the table.
  Its input row is built from published values (ATel 16546 for the WXT
  position, 2.1 arcmin 90% C.L. radius, flux range and trigger time; FXT
  position as the counterpart coordinate; Xiao et al. 2025 and Potter et al.
  2024 for the CV / intermediate-polar classification). Missing quantities are
  left empty; the flux is the midpoint of the published 5-7e-12 range and is
  flagged as such.

Rows for the two in-table sources are read from the EP WXT source-table CSV
(not bundled; pass ``--csv``). Each source is screened in two views through a
real in-memory MCP session calling ``screen_ep_candidates``:

* ``as_reported`` — keeps the reference counterpart / SIMBAD classification.
* ``blind`` — strips the known-source labels and the reference counterpart;
  only position, pos_err, flux and time remain.

``confidence=0.90`` is the confirmed pos_err convention (arcmin, 90% radius);
``local_density_per_deg2=100`` is still illustrative, not measured. The report
is a three-source smoke/directional check, not an accuracy estimate.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from demo_c_real_comparison import DEFAULT_OUTPUT_DIR, _run_mode
from demo_c_wxt_support import build_dataset, load_csv_rows

from ep_mcp.models.screening import (
    CounterpartEntry,
    EvaluationCase,
    FieldContext,
    GroundTruth,
    ScreeningCandidate,
    ScreeningDataset,
    ScreeningLocalization,
    SimbadClassification,
    XRayProperties,
)

# --- EP240309a input, taken literally from the literature -------------------
EP240309A_NAME = "EP240309a"
EP240309A_TRIGGER_UTC = "2024-03-09 01:44:59"
EP240309A_RA = 178.57
EP240309A_DEC = -50.29
EP240309A_POS_ERR_ARCMIN = 2.1  # radius, 90% C.L. statistical + systematic
EP240309A_FLUX_RANGE = (5.0e-12, 7.0e-12)  # 0.5-4 keV, ATel 16546
EP240309A_FLUX = 6.0e-12  # midpoint of the published range (flagged)
EP240309A_CP_RA = 178.566  # FXT position, ATel 16546
EP240309A_CP_DEC = -50.303
EP240309A_CP_ERR = 10.0

EP240309A_ROW: dict[str, str] = {
    "src_name": EP240309A_NAME,
    "source_id": "ATel-16546",
    "obs_id": "08500000016",
    "obs_time": EP240309A_TRIGGER_UTC,
    "ra": f"{EP240309A_RA}",
    "dec": f"{EP240309A_DEC}",
    "pos_err": f"{EP240309A_POS_ERR_ARCMIN}",
    "flux": f"{EP240309A_FLUX:.1e}",
    "significance": "",
    "tags": "[]",
    "simbad_name": EP240309A_NAME,
    "r_ra": f"{EP240309A_CP_RA}",
    "r_dec": f"{EP240309A_CP_DEC}",
    "category": "CV",
    "classification": "Intermediate polar",
}

LITERATURE: dict[str, list[dict[str, str]]] = {
    "AT 2019wey": [
        {
            "citation": "Yao et al. 2021, ApJ 920, 120",
            "doi": "10.3847/1538-4357/ac15f9",
            "arxiv": "2012.00169",
            "role": "多波段证认：银河系 LMXB，黑洞候选，硬态 Γ≈1.8",
        },
        {
            "citation": "Yao et al. 2021, ApJ 920, 121",
            "doi": "10.3847/1538-4357/ac15f8",
            "arxiv": "2012.00160",
            "role": "X 射线综合报告与能谱/时序",
        },
    ],
    "X Per": [
        {
            "citation": "La Palombara & Mereghetti 2007, A&A 474, 137",
            "doi": "10.1051/0004-6361:20077970",
            "arxiv": "0706.3972",
            "role": "XMM-Newton：X 射线脉冲星，自转约 837-839 s",
        },
        {
            "citation": "Reig 2011, Ap&SS 332, 1",
            "doi": "",
            "arxiv": "",
            "role": "Be/X 射线双星综述：X Per 为持续型 Be/中子星 HMXB 原型",
        },
    ],
    EP240309A_NAME: [
        {
            "citation": "Ling et al. 2024, ATel #16546",
            "doi": "",
            "arxiv": "",
            "role": "WXT 位置 (178.57,-50.29)、2.1′ 半径 90% C.L.（stat+sys）、"
            "触发时刻 2024-03-09T01:44:59 UTC、0.5-4 keV 通量 5-7e-12、"
            "FXT 位置 (178.566,-50.303) 约 10″",
        },
        {
            "citation": "Xiao et al. 2025, A&A 701, A19",
            "doi": "10.1051/0004-6361/202554876",
            "arxiv": "2507.08304",
            "role": "FXT 发现 231 s 脉动、kT>11 keV、d=309.5 pc、"
            "0.3-10 keV 光度约 2e32 erg/s",
        },
        {
            "citation": "Potter et al. 2024, MNRAS 532, L21",
            "doi": "",
            "arxiv": "2405.01996",
            "role": "光学光谱/测光证认为 intermediate polar（CV）："
            "轨道 3.7614 h、白矮星自转 238.2 s",
        },
    ],
}

KINDS: dict[str, str] = {
    "AT 2019wey": "XRB 正样本（LMXB，黑洞候选）",
    "X Per": "XRB 正样本（HMXB，Be/中子星持续脉冲星）",
    EP240309A_NAME: "CV 正样本（中极激变变星）",
}


def _sep_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """Haversine separation in arcseconds."""
    r1, d1, r2, d2 = map(math.radians, (ra1, dec1, ra2, dec2))
    a = (
        math.sin((d2 - d1) / 2) ** 2
        + math.cos(d1) * math.cos(d2) * math.sin((r2 - r1) / 2) ** 2
    )
    return math.degrees(2 * math.asin(math.sqrt(a))) * 3600.0


def _ep240309a_case(
    *, blind: bool, confidence: float, density: float
) -> EvaluationCase:
    candidate = ScreeningCandidate(
        candidate_id=EP240309A_NAME,
        name=EP240309A_NAME,
        aliases=["ATel-16546", "08500000016", "EP J115415.8-501810"],
        trigger_time=datetime(2024, 3, 9, 1, 44, 59, tzinfo=UTC),
        localization=ScreeningLocalization(
            ra_deg=EP240309A_RA,
            dec_deg=EP240309A_DEC,
            radius_arcsec=EP240309A_POS_ERR_ARCMIN * 60.0,
            confidence=confidence,
            error_kind="stat+sys",
        ),
        xray=XRayProperties(
            instrument="WXT",
            flux_erg_cm2_s=EP240309A_FLUX,
        ),
        field=FieldContext(local_density_per_deg2=density),
        flare_hit=None if blind else False,
        counterparts=[]
        if blind
        else [
            CounterpartEntry(
                entry_id="ep-followup-1",
                catalog="EP FXT follow-up position (ATel 16546); optical class (Potter et al. 2024)",
                catalog_id="EP240309a",
                ra_deg=EP240309A_CP_RA,
                dec_deg=EP240309A_CP_DEC,
                pos_error_arcsec=EP240309A_CP_ERR,
                simbad=SimbadClassification(
                    main_id="EP240309a",
                    object_type="Intermediate polar",
                    classifications=["CV", "Intermediate polar"],
                ),
            )
        ],
    )
    return EvaluationCase(
        candidate=candidate,
        evaluation=GroundTruth(
            category="known_cv",
            expected_label="known-CV",
            note=(
                "literature classification (ATel 16546; Potter et al. 2024; "
                "Xiao et al. 2025), not a source-table label"
            ),
        ),
    )


def _dataset(
    table_rows: list[dict[str, str]],
    *,
    blind: bool,
    confidence: float,
    density: float,
    dataset_id: str,
) -> ScreeningDataset:
    dataset = build_dataset(
        table_rows,
        blind=blind,
        confidence=confidence,
        density_per_deg2=density,
        dataset_id=dataset_id,
    )
    dataset.cases.append(
        _ep240309a_case(blind=blind, confidence=confidence, density=density)
    )
    dataset.provenance += (
        " EP240309a is not in the table; its single case is built from "
        "published values: ATel 16546 (Ling et al. 2024) for RA/Dec = "
        "178.57/-50.29, pos_err 2.1 arcmin (90% C.L. stat+sys), trigger "
        "2024-03-09T01:44:59 UTC and 0.5-4 keV flux 5-7e-12 erg/cm2/s "
        "(midpoint 6e-12 used, flagged); FXT position 178.566/-50.303 "
        "(~10 arcsec) as the counterpart coordinate; classification "
        "'Intermediate polar' from Potter et al. 2024 (MNRAS 532, L21) and "
        "Xiao et al. 2025 (A&A 701, A19). Missing WXT significance stays empty."
    )
    return dataset


def _source_block(
    name: str,
    selected_rows: list[dict[str, str]],
    candidates: dict[str, dict[str, Any]],
    *,
    blind: bool,
) -> dict[str, Any]:
    ids = [row["src_name"].strip() for row in selected_rows]
    labels: Counter[str] = Counter()
    hard: Counter[str] = Counter()
    decisions: Counter[str] = Counter()
    for cid in ids:
        d = candidates[cid]
        labels[d["verdict"]["label"]] += 1
        hard[d["verdict"]["hard_rule_id"] or "none"] += 1
        decisions[d["crossmatch"]["decision"]] += 1
    block: dict[str, Any] = {
        "rows": len(selected_rows),
        "label_counts": dict(sorted(labels.items())),
        "hard_rule_counts": dict(sorted(hard.items())),
        "crossmatch_decision_counts": dict(sorted(decisions.items())),
    }
    if selected_rows:
        pos_err = [float(row["pos_err"]) for row in selected_rows]
        flux = [float(row["flux"]) for row in selected_rows]
        sig = [
            float(row["significance"])
            for row in selected_rows
            if row["significance"].strip()
        ]
        block["inputs"] = {
            "obs_ids": len({row["obs_id"] for row in selected_rows}),
            "pos_err_arcmin_range": [round(min(pos_err), 3), round(max(pos_err), 3)],
            "flux_erg_cm2_s_range": [min(flux), max(flux)],
            "significance_range": (
                [round(min(sig), 3), round(max(sig), 3)] if sig else None
            ),
            "categories": sorted({row["category"] for row in selected_rows}),
            "classifications": sorted(
                {row["classification"] for row in selected_rows}
            ),
        }
    return block


def _ep240309a_detail(
    as_reported_candidates: dict[str, dict[str, Any]],
    blind_candidates: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    sep = _sep_arcsec(
        EP240309A_RA, EP240309A_DEC, EP240309A_CP_RA, EP240309A_CP_DEC
    )
    cp = as_reported_candidates[EP240309A_NAME]

    def _one(d: dict[str, Any]) -> dict[str, Any]:
        return {
            "label": d["verdict"]["label"],
            "tier": d["verdict"]["tier"],
            "score": d["verdict"]["score"],
            "hard_rule_id": d["verdict"]["hard_rule_id"],
            "crossmatch_decision": d["crossmatch"]["decision"],
            "p_chance": (
                None
                if d["crossmatch"]["p_chance"] is None
                else round(d["crossmatch"]["p_chance"], 4)
            ),
            "sigma_ep_arcsec": (
                None
                if d["crossmatch"]["sigma_ep_arcsec"] is None
                else round(d["crossmatch"]["sigma_ep_arcsec"], 1)
            ),
            "match_radius_arcsec": (
                None
                if d["crossmatch"]["match_radius_arcsec"] is None
                else round(d["crossmatch"]["match_radius_arcsec"], 1)
            ),
            "reasons": d["verdict"]["reasons"][:4],
            "missing_count": len(d["missing"]),
        }

    return {
        "inputs": {
            "trigger_time_utc": "2024-03-09T01:44:59Z (ATel 16546)",
            "obs_id": "08500000016",
            "ra_deg": EP240309A_RA,
            "dec_deg": EP240309A_DEC,
            "pos_err_arcmin": EP240309A_POS_ERR_ARCMIN,
            "pos_err_note": "radius, 90% C.L. statistical and systematic (ATel 16546)",
            "radius_arcsec": EP240309A_POS_ERR_ARCMIN * 60.0,
            "flux_erg_cm2_s": EP240309A_FLUX,
            "flux_reported_range": list(EP240309A_FLUX_RANGE),
            "flux_note": "0.5-4 keV range 5e-12 to 7e-12 erg/cm2/s; midpoint used",
            "significance": None,
            "counterpart": {
                "ra_deg": EP240309A_CP_RA,
                "dec_deg": EP240309A_CP_DEC,
                "pos_error_arcsec": EP240309A_CP_ERR,
                "separation_arcsec": round(sep, 1),
                "classification": "Intermediate polar (CV)",
                "source": "FXT position and optical class, ATel 16546 + Potter et al. 2024",
            },
            "expected_label": "known-CV",
        },
        "as_reported": _one(cp),
        "blind": _one(blind_candidates[EP240309A_NAME]),
    }


async def _build(
    csv_path: Path, confidence: float, density: float
) -> dict[str, Any]:
    _, source_rows = load_csv_rows(csv_path)
    selected: dict[str, list[dict[str, str]]] = {}
    for name in ("AT 2019wey", "X Per"):
        selected[name] = [
            row for row in source_rows if row["simbad_name"].strip() == name
        ]
    if len(selected["AT 2019wey"]) == 0 or len(selected["X Per"]) == 0:
        raise SystemExit(
            "CSV lacks AT 2019wey or X Per rows; pass the 2026-11-16..19 WXT table"
        )
    table_rows = selected["AT 2019wey"] + selected["X Per"]

    stored: dict[str, dict[str, Any]] = {}
    for view, blind in (("as_reported", False), ("blind", True)):
        dataset = _dataset(
            table_rows,
            blind=blind,
            confidence=confidence,
            density=density,
            dataset_id=f"demo-c-three-source-{view}",
        )
        stored[view] = await _run_mode(dataset)

    candidates: dict[str, dict[str, dict[str, Any]]] = {}
    for view in ("as_reported", "blind"):
        candidates[view] = {
            dossier["candidate"]["candidate_id"]: dossier
            for dossier in stored[view]["dossiers"]
        }

    sources: list[dict[str, Any]] = []
    for name in ("AT 2019wey", "X Per"):
        rows = selected[name]
        asrep = _source_block(name, rows, candidates["as_reported"], blind=False)
        blind_block = _source_block(name, rows, candidates["blind"], blind=True)
        sources.append(
            {
                "name": name,
                "kind": KINDS[name],
                "in_local_table": True,
                "literature": LITERATURE[name],
                "as_reported": asrep,
                "blind": blind_block,
            }
        )
    ep_detail = _ep240309a_detail(
        candidates["as_reported"], candidates["blind"]
    )
    sources.append(
        {
            "name": EP240309A_NAME,
            "kind": KINDS[EP240309A_NAME],
            "in_local_table": False,
            "literature": LITERATURE[EP240309A_NAME],
            "as_reported": ep_detail["as_reported"],
            "blind": ep_detail["blind"],
            "detail": ep_detail["inputs"],
        }
    )

    return {
        "demo": "demo-c-three-source-validation",
        "synthetic": False,
        "via": "MCP screen_ep_candidates (in-memory session, custom three-source repository)",
        "rules_version": stored["as_reported"]["report"]["rules_version"],
        "assumptions": {
            "confidence": confidence,
            "density_per_deg2": density,
            "notice": (
                "confidence=0.90 为已确认口径（pos_err 角分、90% 包含半径）；"
                "局地源密度 100 deg⁻² 是示意值，不是实测值；三个源用于方向性验证，"
                "不构成准确率。"
            ),
        },
        "sources": sources,
        "findings": _findings(sources),
        "limitations": [
            "AT 2019wey 与 X Per 的 19+19 行来自本地 2026-11-16 至 11-18 WXT 源表；"
            "表内期望标签取自 category/classification，与 as_reported 的参考对应体同源，"
            "不是独立真值，只能说明链路自洽。",
            "EP240309a 不在本地源表，其输入由文献数值手工构造（ATel 16546、Xiao et al. 2025、"
            "Potter et al. 2024）；对应体坐标取 FXT 位置，分类为文献已证认，不是 2024-03 当时"
            " 的 WXT 原始数据库记录。",
            "EP240309a 的 WXT 显著性与通量误差未在文献中给出，保持为空；flux 取 ATel 所报"
            " 5e-12–7e-12 范围的中点 6e-12。",
            "局地源密度 100 deg⁻² 为示意值，影响匹配层 p_chance 判定（EP240309a 对应体偏移"
            "约 48″，在该密度下落入 p_chance_too_high）；规则 0.2 要求 S1-S3 仅在匹配判定为"
            " reliable_unique 时触发，因此三源在 as_reported 视图下也判 insufficient；"
            "若按实测密度或更准确的对应体位置得到 reliable_unique，则恢复 S1 的 known-* 标签。",
            "confidence=0.90 与 k_match=3.0 的组合下，p_chance 与匹配半径都是示意密度下的"
            "演示结果，不是真实准确率。",
        ],
    }


def _findings(sources: list[dict[str, Any]]) -> list[str]:
    out = []
    for s in sources:
        name = s["name"]
        if s.get("in_local_table"):
            ar = s["as_reported"]
            bl = s["blind"]
            reliable = ar["crossmatch_decision_counts"].get("reliable_unique", 0)
            out.append(
                f"{name}：{ar['rows']} 行；as_reported 标签 {_fmt_counts(ar['label_counts'])}"
                f"（硬规则 {_fmt_counts(ar['hard_rule_counts'])}，匹配判定 "
                f"{_fmt_counts(ar['crossmatch_decision_counts'])}，其中 reliable_unique "
                f"{reliable} 行）；blind 标签 {_fmt_counts(bl['label_counts'])}"
                f"（匹配判定 {_fmt_counts(bl['crossmatch_decision_counts'])}）。"
            )
        else:
            ar = s["as_reported"]
            bl = s["blind"]
            out.append(
                f"{name}：文献行 1 条；as_reported 判决 {ar['label']}（tier={ar['tier']}，"
                f"硬规则 {ar['hard_rule_id']}，匹配判定 {ar['crossmatch_decision']}，"
                f"p_chance={ar['p_chance']}，sigma_ep={ar['sigma_ep_arcsec']}″，"
                f"匹配半径={ar['match_radius_arcsec']}″）；blind 判决 {bl['label']}"
                f"（硬规则 {bl['hard_rule_id']}，匹配判定 {bl['crossmatch_decision']}）。"
            )
    out.append(
        "三源均为已知源，但规则 0.2 要求 S1-S3 仅在匹配判定为 reliable_unique 时触发："
        "在 confidence=0.90、密度 100 deg⁻²（示意）下，三源 39 条 as_reported 候选"
        "没有一条达到 reliable_unique（X Per 19/19、EP240309a 1/1 为 p_chance_too_high，"
        "AT 2019wey 14/19 为 p_chance_too_high、5/19 为 ambiguous），因此 as_reported "
        "也全部判 insufficient，不再给出 known-* 标签；blind 视图同样全部 insufficient。"
    )
    out.append(
        "与收紧前（规则 0.1）的差异：当时 S1 只读 F11 分类、不检查匹配质量，三源均得到 "
        "known-XRB / known-CV；现在标签受匹配质量约束，代价是在示意密度下已知源也拿不到"
        "已知标签。真实密度与更准确的对应体位置一旦确认，reliable_unique 才会出现。"
    )
    return out


def _fmt_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{key}×{value}" for key, value in counts.items()) or "-"


def _markdown(report: dict[str, Any]) -> str:
    a = report["assumptions"]
    lines = [
        "# Demo C 三源验证（AT 2019wey / X Per / EP240309a）",
        "",
        f"- 入口：{report['via']}",
        f"- 规则版本：`{report['rules_version']}`；数据：`synthetic=false`",
        f"- 口径：`confidence={a['confidence']:g}`（已确认）；"
        f"局地密度 `{a['density_per_deg2']:g} deg⁻²`（示意）",
        f"- 注意：{a['notice']}",
        "",
        "## 1. 三源结果总表",
        "",
        "| 源 | 类型 | 表内行数 | as_reported 标签 | 硬规则 | 匹配判定 | blind 标签 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in report["sources"]:
        if s.get("in_local_table"):
            lines.append(
                "| {name} | {kind} | {rows} | {lab} | {hard} | {dec} | {bl} |".format(
                    name=s["name"],
                    kind=s["kind"],
                    rows=s["as_reported"]["rows"],
                    lab=_fmt_counts(s["as_reported"]["label_counts"]),
                    hard=_fmt_counts(s["as_reported"]["hard_rule_counts"]),
                    dec=_fmt_counts(s["as_reported"]["crossmatch_decision_counts"]),
                    bl=_fmt_counts(s["blind"]["label_counts"]),
                )
            )
        else:
            ar = s["as_reported"]
            bl = s["blind"]
            lines.append(
                f"| {s['name']} | {s['kind']} | 0（文献行 1 条） | "
                f"{ar['label']}×1 | {ar['hard_rule_id']} | "
                f"{ar['crossmatch_decision']} | {bl['label']}×1 |"
            )

    lines += ["", "## 2. 逐源详情与具体论文", ""]
    for s in report["sources"]:
        lines += [f"### 2.{report['sources'].index(s) + 1} {s['name']} — {s['kind']}", ""]
        lines += ["- 文献："]
        for lit in s["literature"]:
            bits = [lit["citation"]]
            if lit.get("doi"):
                bits.append(f"DOI: {lit['doi']}")
            if lit.get("arxiv"):
                bits.append(f"arXiv:{lit['arxiv']}")
            lines.append(f"  - {'；'.join(bits)} — {lit['role']}")
        if s.get("in_local_table"):
            inp = s["as_reported"].get("inputs", {})
            lines.append(
                "- 输入：{rows} 行、{obs} 个 obs、pos_err {pe}′、flux {flux} erg/cm²/s、"
                "显著性 {sig}、分类 {cls}。".format(
                    rows=s["as_reported"]["rows"],
                    obs=inp.get("obs_ids"),
                    pe="–".join(str(v) for v in inp.get("pos_err_arcmin_range", [])),
                    flux="–".join(f"{v:.2e}" for v in inp.get("flux_erg_cm2_s_range", [])),
                    sig="–".join(str(v) for v in (inp.get("significance_range") or [])),
                    cls=" / ".join(
                        inp.get("categories", []) + inp.get("classifications", [])
                    ),
                )
            )
            lines.append(
                f"- as_reported：标签 {_fmt_counts(s['as_reported']['label_counts'])}，"
                f"硬规则 {_fmt_counts(s['as_reported']['hard_rule_counts'])}，"
                f"匹配判定 {_fmt_counts(s['as_reported']['crossmatch_decision_counts'])}。"
            )
            lines.append(
                f"- blind：标签 {_fmt_counts(s['blind']['label_counts'])}，"
                f"匹配判定 {_fmt_counts(s['blind']['crossmatch_decision_counts'])}。"
            )
        else:
            det = s["detail"]
            ar = s["as_reported"]
            bl = s["blind"]
            lines.append(
                f"- 输入（文献构造，非源表）：RA {det['ra_deg']}°, Dec {det['dec_deg']}°, "
                f"pos_err {det['pos_err_arcmin']}′（{det['pos_err_note']}），"
                f"触发 {det['trigger_time_utc']}，flux {det['flux_erg_cm2_s']:.1e} erg/cm²/s"
                f"（{det['flux_note']}），显著性 {det['significance']}。"
            )
            cp = det["counterpart"]
            lines.append(
                f"- 对应体：RA {cp['ra_deg']}°, Dec {cp['dec_deg']}°（{cp['source']}），"
                f"与 WXT 位置夹角 {cp['separation_arcsec']}″，分类 {cp['classification']}，"
                f"期望 {det['expected_label']}。"
            )
            lines.append(
                f"- as_reported：判决 {ar['label']}，tier={ar['tier']}，硬规则 {ar['hard_rule_id']}，"
                f"匹配判定 {ar['crossmatch_decision']}（p_chance={ar['p_chance']}，"
                f"sigma_ep={ar['sigma_ep_arcsec']}″，匹配半径={ar['match_radius_arcsec']}″）。"
            )
            lines.append(f"- blind：判决 {bl['label']}，硬规则 {bl['hard_rule_id']}，"
                         f"匹配判定 {bl['crossmatch_decision']}。")
        lines.append("")

    lines += ["", "## 3. 结论", ""]
    lines += [f"- {item}" for item in report["findings"]]
    lines += ["", "## 4. 限制", ""]
    lines += [f"- {item}" for item in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--csv",
        type=Path,
        required=True,
        help="Path to the EP WXT source-table CSV (wxt_so_*.csv).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for three_source_validation_report.{json,md}.",
    )
    parser.add_argument("--confidence", type=float, default=0.90)
    parser.add_argument("--density-per-deg2", type=float, default=100.0)
    args = parser.parse_args()

    report = asyncio.run(
        _build(args.csv, args.confidence, args.density_per_deg2)
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "three_source_validation_report.json"
    md_path = args.output_dir / "three_source_validation_report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")


if __name__ == "__main__":
    main()
