# Demo C WXT 数据包解析与筛选链路

`examples/demo_c_wxt_package.py` 把 EP WXT 下行产品包（`ep<obs_id>wxtCMOS<n>...zip`）解析成 Demo C 数据集 JSON，并经由内存 MCP 会话调用 `screen_ep_candidates` 跑完筛选链路。原始压缩包不入库，通过 `--source` 传入目录或 zip 文件。

## 1. 数据包内容

每个产品包包含：

- `ep<obs_id>wxt<n>.cat`：FITS 源表，`OBJECTS` 扩展含 `RA`、`DEC`、`POS_ERR`（单位度）、`NET_RATE`（count/s）、`NET_COUNTS`、`BKG_COUNTS`、`EXPTIME`（s）、`SRC_SIGNIFICANCE`、`ELONGATION`、`CLASS_STAR` 等。
- 可选的单源产品 `sN.pha`（源谱，1024 道）、`sN.lc`（1 s 分箱光变）、`*.rmf`（含 `EBOUNDS` 通道-能量表）。只有探测到源的探测器包才带这些文件。
- 产品报告 PDF、图像、事件文件等，本脚本不读取。

## 2. 字段映射（不造值）

| Demo C 字段 | 来源 | 说明 |
| --- | --- | --- |
| `localization.ra_deg` / `dec_deg` | `RA` / `DEC` | 度，ICRS |
| `localization.radius_arcsec` | `POS_ERR × 3600` | 度为原单位（×3600 得角秒，与源表 `pos_err` 角分×60 同一尺度）；包含概率已确认为 0.90，原样包视图仍保留 `null` 作基线 |
| `xray.hardness_ratio` | `sN.pha` + RMF `EBOUNDS` | `(2–4 keV 计数)/(0.5–2 keV 计数)`；无 PHA/RMF 的行留空 |
| `trigger_time` | `DATE-OBS` | 观测开始时刻（UTC），不是警报触发时刻 |
| `aliases` | `obs_id`、探测器、目录行号 | 仅作标识 |
| `flux_erg_cm2_s` | 留空 | 包内只有计数率；转化成能通量需能谱模型/ARF 定标 |
| `duration_ks` | 留空 | `EXPTIME` 是曝光时间，不是暂现源持续时间 |
| `flickering` | 留空 | 单源光变统计只写入报告作诊断，未设阈值映射 |
| `field.local_density_per_deg2` | 留空 | 包内无局地源密度 |
| `flare_hit` / `counterparts` | 留空 | 包内无耀发标签、无对应体表 |

每行 `evaluation` 记为 `boundary / insufficient`，只用于链路验证，不充当真值。

## 3. 筛选结果

用 2026-12-16 两个观测段的 7 个 WXT 产品包（`00109323222`：wxt10、wxt20、wxt43；`01709323224`：wxt11、wxt19、wxt27、wxt35）实测：

- 共 7 个包、5 条源检测（wxt20、wxt19、wxt27 目录为空；wxt35 有 2 条）。
- 5 条源检测都有 PHA/RMF，硬度比 0.197–0.854（均为软谱）；wxt35 两条源共用同一 RMF。
- 原样包视图（`confidence=null`）：5 条全部 `insufficient`，匹配判定 `confidence_undetermined×5`，无硬规则命中。
- 补值视图（`confidence=0.9`、密度 `100 deg⁻²` 示意）：5 条全部 `insufficient`，匹配判定 `no_counterpart×5`，`F00.p_chance` 0.427–0.795，硬规则 `S4×4、none×1`（其中 1 条得分不足且缺 12 项特征）。包内没有对应体与多波段信息，补上置信度与密度只能走到匹配层，最终仍判 insufficient（规则 0.2 起非 `reliable_unique` 一律 `insufficient`，本结论不变）。

生成物：

| 文件 | 内容 |
| --- | --- |
| `benchmarks/demo_c/wxt_package_dataset.json` | 原样包视图的 Demo C 数据集 JSON（`confidence=null`），可直接传给 `screen_demo_c.py --dataset` |
| `benchmarks/demo_c/wxt_package_report.{json,md}` | 数据包清单、解析结果、两种视图的统计与逐条结果 |
| `benchmarks/demo_c/wxt_package_rows.csv` | 5 条源检测的逐行明细（含硬度比、计数与两视图标签） |

## 4. 复现

```powershell
.venv/Scripts/python.exe examples/demo_c_wxt_package.py --source "path/to/ep date"
.venv/Scripts/python.exe examples/screen_demo_c.py --dataset benchmarks/demo_c/wxt_package_dataset.json -o out/wxt_package_screen.json
# 换假设值
.venv/Scripts/python.exe examples/demo_c_wxt_package.py --source "path/to/ep date" --confidence 0.9 --density-per-deg2 10
```

## 5. 限制

1. 5 条源检测来自 2 个观测段，包内无独立真值，不能给出准确率结论。
2. 硬度比是原始计数比，未扣除本底谱（`sNbk.pha`）、未做 ARF/RMF 拟合；仅作为 F02 输入特征。
3. 没有对应体表；要得到类型标签，仍需接入 Gaia/AllWISE/LAMOST 对应体查询与 EPSC 确认的 `confidence`、实测局地密度。
4. 补值视图的 `confidence=0.9` 为已确认口径（`pos_err` 为角分、90% 包含半径）；密度 `100 deg⁻²` 是示意占位，不是实测密度。
