# WXT 位置误差标定（FXT 主源锚定，v0）

- 入口：`examples/wxt_error_calibration.py`；只读读取 FXT 官方源表、WXT 源表导出与 WXT 单源包
- FXT 官方源表：1006 行、65 个 obs（2026-12-20T02:31:16Z 至 2026-12-21T23:34:59Z UTC）；锚点 3 个，取每个 obs 的 FXTA 最高 SNR 源
- 现成 WXT 数据：源表 1236 条检测 / 60 个 obs（2026-11-16 00:16:27 至 2026-11-18 09:10:43 UTC）；WXT 单源包 5 条检测（2026-12-16 03:52:06 至 2026-12-16 12:14:23 UTC）
- 匹配约束：`θ ≤ 3 × pos_err` 且 `|Δt| ≤ 24 h`，取夹角最小者；`pos_err` 按已确认口径为 90% 包含半径（源表角分 ×60，单源包度 ×3600）

**本次结论：匹配 0 对，标定状态 `not_computable_no_overlapping_wxt_detection`。**现有 WXT 数据没有任何检测落在 3 个选定 FXT 锚点的同期天区内，无法给出包含率、q90 或尺度因子；本版不产生任何标定数值。

- 选定 obs_id：06800001993、08500000710、11916657371（其余 FXT 源表 obs 不参与）

## 1. FXT 主源锚点

| obs_id | 目标 | FXTA 主源 | RA (°) | Dec (°) | RA/Dec 误差（″） | SNR | FXTB 最高 SNR 源与 FXTA 夹角（″） | 观测时刻（UTC） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 06800001993 | EP J0547+4627 | EPF_J054707.2+462808 | 86.7825 | 46.4683 | 1.6/1.1 | 30.9 | 6.45 | 2026-12-20T23:39:04Z |
| 08500000710 | EP261221a | EPF_J021548.7+174549 | 33.9527 | 17.7638 | 0.6/0.6 | 57.0 | 0.77 | 2026-12-21T12:17:55Z |
| 11916657371 | 2RXS J171234.9+710741 | EPF_J171234.5+710740 | 258.1421 | 71.1274 | 3.9/1.7 | 15.5 | 2.26 | 2026-12-21T22:21:53Z |

FXTA/FXTB 夹角是同一观测内两个探测器的最高 SNR 源之间的夹角，用来佐证锚点位置重复性；FXT 误差（≤4″）相对 WXT `pos_err`（约 110–215″）可忽略，未做误差卷积。

## 2. 锚点与现有 WXT 检测的距离

| obs_id | 目标 | 最近 WXT 检测夹角（″） | 该源 pos_err（″） | 该源观测时刻（UTC） | 时间差（h） | 来源 | 时间约束内最近夹角（″） | 满足两项约束的候选数 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 06800001993 | EP J0547+4627 | 4691.6 | 163.2 | 2026-11-16 17:14:09 | 822.4 | table（06800001926 / ep06800001926wxt4s2） | - | 0 |
| 08500000710 | EP261221a | 11447.8 | 172.1 | 2026-11-16 15:32:54 | 836.8 | table（06800001928 / ep06800001928wxt12s1） | - | 0 |
| 11916657371 | 2RXS J171234.9+710741 | 33737.0 | 161.9 | 2026-11-16 12:07:09 | 850.2 | table（11916657059 / ep11916657059wxt38s1） | - | 0 |

## 3. 标定统计

无法计算：本次运行的匹配对为 0。

- 3 个 FXT 锚点到最近 WXT 检测的夹角为：06800001993 4691.6″、08500000710 11447.8″、11916657371 33737.0″，远大于任何 `pos_err`（约 110–215″），且时间差为数天至数周。
- 也就是说，现有 WXT 素材（时间范围见上）与这些 FXT 观测既不同期也不同天区；锚点位置无法与任何 WXT 检测配对。
- 本报告不给包含率、q90、尺度因子或任何默认值；`synthetic=false`，零样本不构成标定。

## 4. 要完成标定需要的数据

- 一份覆盖 **北京时间 2026-12-21 至 2026-12-22** 的 **WXT 源表导出 CSV**（45 列，`wxt_so_*.csv` 或 WXT source list 导出；不是 FXT 源表）。文件放进 `ep date/` 后运行：

```bash
.venv/Scripts/python.exe examples/wxt_error_calibration.py --fxt-src "../ep date/fxt_src_list.csv" --wxt-table "../ep date/<wxt_src_list>.csv" --obs-id 06800001993 --obs-id 08500000710 --obs-id 11916657371
```

- 下载后自查：CSV 为 45 列；搜得到 `06800001993`、`08500000710`、`11916657371`（`06800001998` 不在当前 FXT 源表内）。
- 若源表仍缺这些 obs，则需要对应 obs 的 WXT 单源包（含目标所在 CMOS 模块）；单源包同样可经 `--wxt-package-dir` 纳入。

## 5. 限制

- This is NOT a calibration result unless calibration.status == 'computed'.
- FXT RA Err / Dec Err are per-axis values in arcsec with no stated confidence level; they are <= 4 arcsec and negligible against WXT pos_err of ~110-215 arcsec, so no error convolution is applied.
- Only the three FXT observations present in the FXT source-list export are anchored; 06800001998 is not in the export (rows end at 2026-12-21T23:34:59Z).
- If pos_err is a circular 90% radius, matched pairs should give containment ~0.90, median q ~0.548 and q90 ~1.0; q90 itself is the empirical scale factor to apply to pos_err.
- A time gap bound is applied because a WXT detection in another epoch is only usable for a persistent source; EP261221a is a transient trigger and needs near-simultaneous WXT data.
