"""Locate X-ray sources in EP FXT event files with the event-table TAN WCS.

The EP FXT downlink packages are not bundled with the repository. Each inner
package holds ``fxt/products/*po_cl*.fits`` (cleaned events with GTI/BADPIX),
raw event files (``uf_evt``, ``fsaevt``), attitude/orbit and housekeeping files.
The primary header has no CRVAL/CTYPE, but the ``EVENTS`` extension header
carries table-column WCS keywords:

* ``TCTYP7/8 = RA---TAN / DEC--TAN`` for the ``X`` / ``Y`` columns;
* ``TCRPX7/8 = 300.5``, ``TCRVL7/8 = RA_PNT / DEC_PNT``,
  ``TCDLT7/8 = -/+0.002685739662709 deg/pixel`` (~9.67 arcsec/pixel).

This script reads the zip archives in memory (no file is extracted or
modified), builds that TAN WCS, projects the ``X``/``Y`` columns to RA/Dec and
runs a deliberately simple source finder: one-pixel bins, 3x3 bin smoothing,
threshold on the smoothed counts, non-maximum suppression and a neighbour
centroid. It is NOT the official EP-FXT pipeline: no PSF fit, background
model, vignetting or exposure correction is applied, and no significance or
position error is claimed. What it does give is a reproducible check that the
event tables can be placed on the sky and how well the independent FXTA and
FXTB detectors agree on the brightest source of each observation.

Outputs went to ``benchmarks/fxt_locator/``: a JSON report, a Markdown report
and a per-source CSV.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

import numpy as np
from astropy.coordinates import SkyCoord  # type: ignore[import-untyped]
from astropy.io import fits  # type: ignore[import-untyped]
from astropy.wcs import WCS  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "fxt_locator"
EVENT_NAME = re.compile(r"fxt_(?P<det>[ab])_(?P<obs>\d{11})_")
CSV_COLUMNS = (
    "obs_id",
    "detector",
    "target_name",
    "rank",
    "counts",
    "peak_counts",
    "pixel_x",
    "pixel_y",
    "ra_deg",
    "dec_deg",
    "sep_to_obj_arcsec",
    "sep_to_pnt_arcsec",
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _iter_inner_packages(sources: list[Path]) -> Iterator[dict[str, Any]]:
    """Yield inner package zips, reading outer archives in memory only."""
    for source in sources:
        paths = sorted(p for p in source.glob("*.zip") if not p.name.startswith("._")) if source.is_dir() else [source]
        for path in paths:
            raw = path.read_bytes()
            digest = _sha256(raw)
            with zipfile.ZipFile(io.BytesIO(raw)) as outer:
                inner_names = sorted(
                    name
                    for name in outer.namelist()
                    if name.lower().endswith(".zip")
                    and not name.startswith("__MACOSX")
                    and not name.rsplit("/", 1)[-1].startswith("._")
                )
                if inner_names:
                    for name in inner_names:
                        yield {
                            "outer_file": path.name,
                            "outer_sha256": digest,
                            "outer_bytes": len(raw),
                            "inner_name": name,
                            "inner_bytes": outer.read(name),
                        }
                else:
                    yield {
                        "outer_file": path.name,
                        "outer_sha256": digest,
                        "outer_bytes": len(raw),
                        "inner_name": path.name,
                        "inner_bytes": raw,
                    }


def _event_members(inner: zipfile.ZipFile) -> list[str]:
    """Pick cleaned product events; fall back to raw ``uf_evt`` if absent."""
    products = sorted(
        name
        for name in inner.namelist()
        if "/products/" in name and name.lower().endswith(".fits")
    )
    if products:
        return products
    return sorted(
        name
        for name in inner.namelist()
        if "/event/" in name and "uf_evt" in name and name.lower().endswith(".fits")
    )


def _wcs_from_events(header: fits.Header) -> tuple[WCS, dict[str, Any]] | None:
    """Build the TAN WCS declared by table-column keywords 7/8 (X/Y)."""
    required = (
        "TCRPX7",
        "TCRVL7",
        "TCDLT7",
        "TCTYP7",
        "TCRPX8",
        "TCRVL8",
        "TCDLT8",
        "TCTYP8",
    )
    if any(key not in header for key in required):
        return None
    if header.get("TTYPE7") != "X" or header.get("TTYPE8") != "Y":
        return None
    ctype_x = str(header["TCTYP7"]).upper()
    ctype_y = str(header["TCTYP8"]).upper()
    if not ctype_x.startswith("RA---TAN") or not ctype_y.startswith("DEC--TAN"):
        return None
    wcs = WCS(naxis=2)
    wcs.wcs.ctype = [ctype_x, ctype_y]
    wcs.wcs.crpix = [float(header["TCRPX7"]), float(header["TCRPX8"])]
    wcs.wcs.crval = [float(header["TCRVL7"]), float(header["TCRVL8"])]
    wcs.wcs.cdelt = [float(header["TCDLT7"]), float(header["TCDLT8"])]
    wcs.wcs.cunit = ["deg", "deg"]
    params = {
        "ctype": [ctype_x, ctype_y],
        "crpix": wcs.wcs.crpix.tolist(),
        "crval": wcs.wcs.crval.tolist(),
        "cdelt_deg_per_pixel": wcs.wcs.cdelt.tolist(),
        "pixel_scale_arcsec": abs(float(header["TCDLT7"])) * 3600.0,
    }
    return wcs, params


def _sep_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    first = SkyCoord(ra=ra1, dec=dec1, unit="deg")
    second = SkyCoord(ra=ra2, dec=dec2, unit="deg")
    return float(first.separation(second).to("arcsec").value)


def _detect_sources(
    xs: np.ndarray,
    ys: np.ndarray,
    wcs: WCS,
    *,
    bin_pixels: float,
    min_peak_counts: int,
    max_sources: int,
    nms_pixels: int,
) -> list[dict[str, Any]]:
    """Simple binned peak finder on pixel coordinates (not an official pipeline)."""
    bx = np.floor(xs / bin_pixels).astype(int)
    by = np.floor(ys / bin_pixels).astype(int)
    counts = Counter(zip(bx.tolist(), by.tolist(), strict=True))
    smoothed: dict[tuple[int, int], int] = {}
    for (ix, iy), value in counts.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                key = (ix + dx, iy + dy)
                smoothed[key] = smoothed.get(key, 0) + value
    candidates = sorted(smoothed.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    kept: list[tuple[int, int]] = []
    for (ix, iy), value in candidates:
        if value < min_peak_counts or len(kept) >= max_sources:
            break
        if any(max(abs(ix - kx), abs(iy - ky)) <= nms_pixels for kx, ky in kept):
            continue
        kept.append((ix, iy))
    sources: list[dict[str, Any]] = []
    for rank, (ix, iy) in enumerate(kept, start=1):
        peak_counts = int(smoothed[(ix, iy)])
        center_x = (ix + 0.5) * bin_pixels
        center_y = (iy + 0.5) * bin_pixels
        half = 1.5 * bin_pixels
        sel = (np.abs(xs - center_x) <= half) & (np.abs(ys - center_y) <= half)
        if not sel.any():
            continue
        pixel_x = float(xs[sel].mean())
        pixel_y = float(ys[sel].mean())
        ra, dec = wcs.wcs_pix2world([pixel_x], [pixel_y], 1)
        sources.append(
            {
                "rank": rank,
                "counts": int(sel.sum()),
                "peak_counts": peak_counts,
                "pixel_x": round(pixel_x, 3),
                "pixel_y": round(pixel_y, 3),
                "ra_deg": round(float(ra[0]), 6),
                "dec_deg": round(float(dec[0]), 6),
            }
        )
    by_brightness = sorted(sources, key=lambda item: (-item["peak_counts"], item["rank"]))
    for index, item in enumerate(by_brightness, start=1):
        item["rank"] = index
    return by_brightness


def _pair_detectors(
    sources_a: list[dict[str, Any]],
    sources_b: list[dict[str, Any]],
    radius_arcsec: float,
) -> dict[str, Any]:
    candidates = []
    for a_src in sources_a:
        for b_src in sources_b:
            sep = _sep_arcsec(a_src["ra_deg"], a_src["dec_deg"], b_src["ra_deg"], b_src["dec_deg"])
            if sep <= radius_arcsec:
                candidates.append((sep, a_src["rank"], b_src["rank"]))
    candidates.sort(key=lambda item: item[0])
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs = []
    for sep, a_rank, b_rank in candidates:
        if a_rank in used_a or b_rank in used_b:
            continue
        used_a.add(a_rank)
        used_b.add(b_rank)
        pairs.append({"a_rank": a_rank, "b_rank": b_rank, "sep_arcsec": round(sep, 2)})
    main_a = next((src for src in sources_a if src["rank"] == 1), None)
    main_b = next((src for src in sources_b if src["rank"] == 1), None)
    main_sep = (
        round(
            _sep_arcsec(
                main_a["ra_deg"], main_a["dec_deg"], main_b["ra_deg"], main_b["dec_deg"]
            ),
            2,
        )
        if main_a is not None and main_b is not None
        else None
    )
    return {
        "main_source_sep_arcsec": main_sep,
        "pairs": pairs,
        "unmatched_a_ranks": [s["rank"] for s in sources_a if s["rank"] not in used_a],
        "unmatched_b_ranks": [s["rank"] for s in sources_b if s["rank"] not in used_b],
    }


def _build_report(sources: list[Path], args: argparse.Namespace) -> dict[str, Any]:
    observations: list[dict[str, Any]] = []
    seen_detectors: set[tuple[str, str]] = set()
    duplicates: list[dict[str, str]] = []
    packages: list[dict[str, Any]] = []
    input_files: dict[str, dict[str, Any]] = {}
    for package in _iter_inner_packages(sources):
        inner_bytes = package["inner_bytes"]
        input_files[package["outer_file"]] = {
            "file": package["outer_file"],
            "sha256": package["outer_sha256"],
            "bytes": package["outer_bytes"],
        }
        inner = zipfile.ZipFile(io.BytesIO(inner_bytes))
        members = _event_members(inner)
        used_members: list[str] = []
        for member in members:
            matched = EVENT_NAME.search(member)
            if matched is None:
                continue
            obs_id = matched.group("obs")
            detector = matched.group("det").upper()
            if (obs_id, detector) in seen_detectors:
                duplicates.append(
                    {
                        "obs_id": obs_id,
                        "detector": detector,
                        "inner_name": package["inner_name"],
                        "member": member,
                    }
                )
                continue
            with fits.open(io.BytesIO(inner.read(member))) as hdul:
                if "EVENTS" not in hdul:
                    continue
                data = hdul["EVENTS"].data
                header = hdul["EVENTS"].header
                gti = hdul["GTI"].header if "GTI" in hdul else fits.Header()
                if data is None or "X" not in data.names or "Y" not in data.names:
                    continue
                built = _wcs_from_events(header)
                if built is None:
                    continue
                wcs, wcs_params = built
                xs = np.asarray(data["X"], dtype=float)
                ys = np.asarray(data["Y"], dtype=float)
                finite = np.isfinite(xs) & np.isfinite(ys)
                flags = np.asarray(data["FLAG"]) if "FLAG" in data.names else None
                n_flag_one = int(np.sum(flags == 1)) if flags is not None else None
                xs = xs[finite]
                ys = ys[finite]
                detected = _detect_sources(
                    xs,
                    ys,
                    wcs,
                    bin_pixels=args.bin_pixels,
                    min_peak_counts=args.min_peak_counts,
                    max_sources=args.max_sources,
                    nms_pixels=args.nms_pixels,
                )
                ra_obj = float(header.get("RA_OBJ", "nan"))
                dec_obj = float(header.get("DEC_OBJ", "nan"))
                ra_pnt = float(header.get("RA_PNT", "nan"))
                dec_pnt = float(header.get("DEC_PNT", "nan"))
                for src in detected:
                    src["sep_to_obj_arcsec"] = round(
                        _sep_arcsec(src["ra_deg"], src["dec_deg"], ra_obj, dec_obj), 2
                    )
                    src["sep_to_pnt_arcsec"] = round(
                        _sep_arcsec(src["ra_deg"], src["dec_deg"], ra_pnt, dec_pnt), 2
                    )
                seen_detectors.add((obs_id, detector))
                used_members.append(member)
                observations.append(
                    {
                        "obs_id": obs_id,
                        "detector": f"FXT{detector}",
                        "source_package": package["inner_name"],
                        "member": member,
                        "layer": "products" if "/products/" in member else "event/uf_evt",
                        "target_name": str(header.get("OBJECT", gti.get("OBJECT", ""))),
                        "ra_obj_deg": ra_obj,
                        "dec_obj_deg": dec_obj,
                        "ra_pnt_deg": ra_pnt,
                        "dec_pnt_deg": dec_pnt,
                        "pa_pnt_deg": float(header.get("PA_PNT", "nan")),
                        "date_obs": str(gti.get("DATE-OBS", header.get("DATE-OBS", ""))),
                        "exposure_s": float(gti.get("EXPOSURE", "nan")),
                        "n_events_total": int(len(data)),
                        "n_events_used": int(len(xs)),
                        "n_flag_one": n_flag_one,
                        "wcs": wcs_params,
                        "sources": detected,
                    }
                )
        if used_members:
            packages.append(
                {
                    "inner_name": package["inner_name"],
                    "sha256": _sha256(inner_bytes),
                    "event_members": used_members,
                }
            )
    by_key = {(item["obs_id"], item["detector"]): item for item in observations}
    obs_ids = sorted({item["obs_id"] for item in observations})
    pairs: list[dict[str, Any]] = []
    for obs_id in obs_ids:
        a_obs = by_key.get((obs_id, "FXTA"))
        b_obs = by_key.get((obs_id, "FXTB"))
        if a_obs is None or b_obs is None:
            continue
        result = _pair_detectors(a_obs["sources"], b_obs["sources"], args.match_radius_arcsec)
        pairs.append(
            {
                "obs_id": obs_id,
                "target_name": a_obs["target_name"],
                **result,
            }
        )
    observations.sort(key=lambda item: (item["obs_id"], item["detector"]))
    findings = _findings(observations, pairs)
    report = {
        "demo": "fxt-event-locator",
        "synthetic": False,
        "via": "in-memory zip read; EVENTS table-column WCS (TCTYP7/8, TCRPX7/8, TCRVL7/8, TCDLT7/8)",
        "source_files": [input_files[name] for name in sorted(input_files)],
        "parameters": {
            "bin_pixels": args.bin_pixels,
            "smoothing": "3x3 bins",
            "min_peak_counts": args.min_peak_counts,
            "nms_pixels": args.nms_pixels,
            "max_sources": args.max_sources,
            "match_radius_arcsec": args.match_radius_arcsec,
            "pixel_origin": 1,
            "event_selection": "all events in po_cl product table (FLAG not filtered)",
        },
        "packages": packages,
        "duplicate_detector_records": duplicates,
        "observations": observations,
        "detector_pairs": pairs,
        "findings": findings,
        "limitations": [
            "本脚本自做的源检测是 1 pixel 分箱 + 3x3 平滑 + 邻域质心，"
            "不是 EP-FXT 官方软件输出；无 PSF 拟合、背景模型、vignetting 与曝光改正，"
            "不给显著性、流量与定位误差。",
            "像素坐标按 FITS 1-based 处理；若事件 X/Y 实为 0-based，位置整体平移 ≤ 1 pixel（约 9.7 arcsec），"
            "不影响同一观测 FXTA 与 FXTB 的互差。",
            "po_cl 产品表已做 GRADE/STATUS 筛选，但仍含 FLAG=1 事件；本脚本未再按 FLAG 过滤，"
            "逐探测器 FLAG=1 计数见 JSON 的 n_flag_one。",
            "RA_OBJ/DEC_OBJ 是观测目标或触发坐标（EP J 名称为整数分近似），表内“到 RA_OBJ”的分离只作核对，"
            "不是定位误差；2RXS 目标名给出星表坐标，可作交叉核对。",
            "08500000710 的 FXTB 为 pw 模式，事件只落在约 96x141 pixel 的小窗口内，"
            "其源列表不能与 FXTA 全视场逐源比较；最亮主源仍可用于互检。",
            "本批 FXT 观测（2026-12-20 至 12-22）与本地 WXT 源表（2026-11-16 至 11-19）"
            "时间与天区都不重合，本脚本不构成 WXT-FXT 同源残差标定。",
            "原始 FXT 压缩包不入库；脚本通过 --source 读取，逐行明细写入 fxt_locator_rows.csv。",
        ],
    }
    return report


def _findings(observations: list[dict[str, Any]], pairs: list[dict[str, Any]]) -> list[str]:
    n_det = len(observations)
    n_obs = len({item["obs_id"] for item in observations})
    seps = [p["main_source_sep_arcsec"] for p in pairs if p["main_source_sep_arcsec"] is not None]
    findings = [
        f"读取 {n_obs} 个观测、{n_det} 个探测器事件表；EVENTS 扩展头均带表列 TAN WCS"
        "（TCTYP7/8 = RA---TAN/DEC--TAN，TCRPX7/8 = 300.5，TCRVL7/8 = RA_PNT/DEC_PNT，"
        "TCDLT7/8 = ∓0.00268574 deg/pixel ≈ 9.67″/pixel），X/Y 列可直接投影到天球。",
    ]
    if seps:
        findings.append(
            f"{len(pairs)} 个观测的最亮主源在 FXTA 与 FXTB 两独立探测器间位置差 "
            f"{min(seps):.1f}–{max(seps):.1f}″（中位 {sorted(seps)[len(seps) // 2]:.1f}″），"
            "说明事件表 WCS 可把 FXT 事件放到角秒量级的天球位置。"
        )
    for pair in pairs:
        findings.append(
            f"{pair['obs_id']}（{pair['target_name']}）：FXTA/FXTB 主源差 "
            f"{pair['main_source_sep_arcsec']}″；落 30″ 内的配对 {len(pair['pairs'])} 对，"
            f"FXTA 未配对 {len(pair['unmatched_a_ranks'])} 源、FXTB 未配对 {len(pair['unmatched_b_ranks'])} 源。"
        )
    return findings


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# EP FXT 事件表天球定位与 FXTA/FXTB 一致性",
        "",
        "## 1. 数据与口径",
        "",
        "- 数据源："
        + "、".join(f"`{item['file']}`" for item in report["source_files"])
        + "（只读内存解包，原始文件未改动）",
        "- WCS 来源：`EVENTS` 扩展头的表列关键字；`X`/`Y` 列为 FITS 1-based 像素坐标，"
        "按 TAN 投影转 RA/Dec。",
        "- 源检测：1 pixel 分箱、3×3 平滑、邻域峰值阈值、非极大抑制（Chebyshev 邻域）、"
        "3×3 窗口质心。非 EP-FXT 官方管线，无显著性/流量/定位误差。",
        f"- 参数：bin={report['parameters']['bin_pixels']:g} pixel，"
        f"min_peak_counts={report['parameters']['min_peak_counts']}，"
        f"nms={report['parameters']['nms_pixels']} pixel，"
        f"最多 {report['parameters']['max_sources']} 源/探测器，"
        f"A–B 匹配半径 {report['parameters']['match_radius_arcsec']:g}″。",
        "",
        "## 2. 逐探测器结果",
        "",
        "| obs_id | 探测器 | 目标 | 日期（UTC） | 曝光 (s) | 事件数（用/总） | WCS 像素比例 (″) | 主源 RA (°) | 主源 Dec (°) | 主源计数 | 主源到 RA_OBJ (″) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for obs in report["observations"]:
        wcs = obs["wcs"]
        main = obs["sources"][0] if obs["sources"] else None
        if main is None:
            lines.append(
                f"| {obs['obs_id']} | {obs['detector']} | {obs['target_name']} | {obs['date_obs'][:19]} | "
                f"{obs['exposure_s']:.0f} | {obs['n_events_used']}/{obs['n_events_total']} | "
                f"{wcs['pixel_scale_arcsec']:.2f} | - | - | - | - |"
            )
            continue
        lines.append(
            f"| {obs['obs_id']} | {obs['detector']} | {obs['target_name']} | {obs['date_obs'][:19]} | "
            f"{obs['exposure_s']:.0f} | {obs['n_events_used']}/{obs['n_events_total']} | "
            f"{wcs['pixel_scale_arcsec']:.2f} | {main['ra_deg']:.5f} | {main['dec_deg']:.5f} | "
            f"{main['counts']} | {main['sep_to_obj_arcsec']:.1f} |"
        )
    lines += [
        "",
        "## 3. FXTA / FXTB 一致性",
        "",
        "| obs_id | 目标 | 主源 A–B 差 (″) | 配对 (A rank ↔ B rank : 差值) | 未配对源数 A / B |",
        "| --- | --- | --- | --- | --- |",
    ]
    for pair in report["detector_pairs"]:
        pair_text = "、".join(
            f"{item['a_rank']}↔{item['b_rank']}: {item['sep_arcsec']:.1f}″"
            for item in pair["pairs"]
        ) or "-"
        lines.append(
            f"| {pair['obs_id']} | {pair['target_name']} | {pair['main_source_sep_arcsec']:.1f} | "
            f"{pair_text} | {len(pair['unmatched_a_ranks'])} / {len(pair['unmatched_b_ranks'])} |"
        )
    lines += [
        "",
        "## 4. 发现",
        "",
    ]
    lines += [f"- {item}" for item in report["findings"]]
    lines += [
        "",
        "## 5. 限制",
        "",
    ]
    lines += [f"- {item}" for item in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


def _write_rows_csv(path: Path, report: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        for obs in report["observations"]:
            for src in obs["sources"]:
                writer.writerow(
                    [
                        obs["obs_id"],
                        obs["detector"],
                        obs["target_name"],
                        src["rank"],
                        src["counts"],
                        src["peak_counts"],
                        f"{src['pixel_x']:.3f}",
                        f"{src['pixel_y']:.3f}",
                        f"{src['ra_deg']:.6f}",
                        f"{src['dec_deg']:.6f}",
                        f"{src['sep_to_obj_arcsec']:.2f}",
                        f"{src['sep_to_pnt_arcsec']:.2f}",
                    ]
                )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        nargs="+",
        required=True,
        help="FXT outer/inner zip file(s) or a directory containing *.zip files.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--bin-pixels", type=float, default=1.0)
    parser.add_argument("--min-peak-counts", type=int, default=10)
    parser.add_argument("--max-sources", type=int, default=8)
    parser.add_argument("--nms-pixels", type=int, default=2)
    parser.add_argument("--match-radius-arcsec", type=float, default=30.0)
    args = parser.parse_args()
    if args.bin_pixels <= 0:
        raise SystemExit("bin-pixels must be positive")
    if args.min_peak_counts <= 0:
        raise SystemExit("min-peak-counts must be positive")
    if args.max_sources <= 0:
        raise SystemExit("max-sources must be positive")
    if args.nms_pixels < 0:
        raise SystemExit("nms-pixels must be non-negative")
    if args.match_radius_arcsec <= 0:
        raise SystemExit("match-radius-arcsec must be positive")
    report = _build_report(args.source, args)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "fxt_locator_report.json"
    md_path = args.output_dir / "fxt_locator_report.md"
    rows_path = args.output_dir / "fxt_locator_rows.csv"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    _write_rows_csv(rows_path, report)
    seps = [
        pair["main_source_sep_arcsec"]
        for pair in report["detector_pairs"]
        if pair["main_source_sep_arcsec"] is not None
    ]
    print(
        f"observations: {len(report['observations'])}, "
        f"detector pairs: {len(report['detector_pairs'])}, "
        f"main-source A-B separation: {seps}"
    )
    print(f"saved {json_path}")
    print(f"saved {md_path}")
    print(f"saved {rows_path}")


if __name__ == "__main__":
    main()
