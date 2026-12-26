# Demo C WXT 数据包解析与筛选链路结果

- 数据包：7 个 WXT 产品包，解析出 5 条源检测
- 规则版本：`0.2`；数据：`synthetic=false`
- 入口：MCP screen_ep_candidates (in-memory session, package-derived repository)
- 口径：`POS_ERR` 为度，换算为 `radius_arcsec = POS_ERR × 3600`；包内未声明包含概率，原样视图 `confidence=null`；无能量通量定标、无暂现源持续时间、无对应体表、无耀发标签，对应字段留空。

## 1. 解析的数据包

| 文件 | SHA256（前 16 位） | 观测段 / obs_id | 探测器 | 目录行数 | 日期（UTC） |
| --- | --- | --- | --- | --- | --- |
| `ep00109323222wxtCMOS10l23v2_20261218_221754.zip` | `f5571ddf2e8157af` | 00109323222 | wxt10 | 1 | 2026-12-16T03:52:06.984 |
| `ep00109323222wxtCMOS20l23v2_20261218_221809.zip` | `0fdf3df998c36f1c` | 00109323222 | wxt20 | 0 | 2026-12-16T03:52:06.984 |
| `ep00109323222wxtCMOS43l23v2_20261218_221834.zip` | `ede24e14f51cc279` | 00109323222 | wxt43 | 1 | 2026-12-16T03:52:06.984 |
| `ep01709323224wxtCMOS11l23v1_20261218_221840.zip` | `0601ea6481ff9676` | 01709323224 | wxt11 | 1 | 2026-12-16T12:14:23.984 |
| `ep01709323224wxtCMOS19l23v1_20261218_221854.zip` | `b1ed2ea39cda21e0` | 01709323224 | wxt19 | 0 | 2026-12-16T12:14:23.984 |
| `ep01709323224wxtCMOS27l23v1_20261218_221907.zip` | `a6d5eac212d835c2` | 01709323224 | wxt27 | 0 | 2026-12-16T12:14:23.984 |
| `ep01709323224wxtCMOS35l23v1_20261218_221922.zip` | `a66362340ed50ec5` | 01709323224 | wxt35 | 2 | 2026-12-16T12:14:23.984 |

## 2. 解析出的 Demo C 候选体

| candidate_id | RA (°) | Dec (°) | 误差半径 (″) | NET_RATE (c/s) | 显著性 | 曝光 (s) | 硬度比 (2–4 / 0.5–2 keV) | 光变箱数 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EP-WXT-00109323222-10-1 | 83.6393 | 22.0227 | 108.5 | 6.1528 | 203.92 | 2142.5 | 0.197（3509/17792） | 2143 |
| EP-WXT-00109323222-43-1 | 106.6802 | 66.1451 | 183.0 | 0.0052 | 5.22 | 2524.0 | 0.370（10/27） | 2526 |
| EP-WXT-01709323224-11-1 | 100.2667 | 53.3997 | 150.7 | 0.0042 | 6.33 | 6098.7 | 0.594（41/69） | 6133 |
| EP-WXT-01709323224-35-1 | 61.8788 | 38.0754 | 143.5 | 0.0055 | 6.70 | 6107.0 | 0.495（45/91） | 6109 |
| EP-WXT-01709323224-35-2 | 67.9941 | 36.7577 | 146.6 | 0.0028 | 5.70 | 6107.0 | 0.854（41/48） | 6109 |

## 3. 筛选结果

| 视图 | 口径 | 标签分布 | 匹配判定分布 | 硬规则 | 有类型标签行数 |
| --- | --- | --- | --- | --- | --- |
| package_null | 原样包（confidence=null，密度=null） | insufficient×5 | confidence_undetermined×5 | none×5 | 0 |
| assumed_filled | 补值视图（confidence=0.9，密度=100 deg⁻²） | insufficient×5 | no_counterpart×5 | S4×4, none×1 | 0 |

### 逐候选体（原样包 / 补值视图）

| candidate_id | 原样标签 | 原样匹配判定 | 补值标签 | 补值匹配判定 | 补值硬规则 | 得分（XRB / CV） | 缺失项数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| EP-WXT-00109323222-10-1 | insufficient | confidence_undetermined | insufficient | no_counterpart | none | - | 12 |
| EP-WXT-00109323222-43-1 | insufficient | confidence_undetermined | insufficient | no_counterpart | S4 | - | 0 |
| EP-WXT-01709323224-11-1 | insufficient | confidence_undetermined | insufficient | no_counterpart | S4 | - | 0 |
| EP-WXT-01709323224-35-1 | insufficient | confidence_undetermined | insufficient | no_counterpart | S4 | - | 0 |
| EP-WXT-01709323224-35-2 | insufficient | confidence_undetermined | insufficient | no_counterpart | S4 | - | 0 |

## 4. 发现

- 解析出 7 个数据包、5 条源检测；5 条有 PHA/RMF 可计算硬度比（范围 0.197–0.854）。
- 原样包视图（confidence=null）：标签分布 insufficient×5，匹配判定 confidence_undetermined×5；按既定契约，定位包含概率未定时不做对应体匹配、不给出类型标签。
- 补值视图（confidence=0.9、密度=100 deg⁻²）：标签分布 insufficient×5，匹配判定 no_counterpart×5，硬规则 S4×4, none×1，有类型标签 0 行；F00.p_chance 范围 0.427–0.795。包内没有对应体与多波段信息，补 confidence/密度只能走到匹配层；S4（机会对齐概率过高，或无光学/红外对应体且无深空上限）与特征缺失使全部候选体仍为 insufficient。
- 链路已实测跑通：WXT zip → FITS 目录/光谱/光变 → Demo C 数据集 JSON → MCP screen_ep_candidates → 筛选结果与逐条档案；生成的 dataset JSON 可直接传给 examples/screen_demo_c.py --dataset。

## 5. 限制

- WXT 产品包只提供源检测与计数率；flux_erg_cm2_s 需要能谱模型/ARF 定标，未换算。
- EXPTIME 是观测曝光而非暂现源持续时间，duration_ks 留空；单源光变统计仅作诊断，未映射 flickering。
- 硬度比是 sN.pha 原始计数比 (2–4 keV)/(0.5–2 keV)，未扣除背景谱、未做 ARF/RMF 拟合，仅作为 F02 输入特征。
- trigger_time 取观测 DATE-OBS（UTC），不是警报触发时刻。
- 补值视图的 confidence=0.9 为已确认口径（pos_err 为 90% 包含半径，角分；包内 POS_ERR 以度给出，×3600 后为同一尺度）；密度 100 deg⁻² 为示意值，不是实测密度，不是准确率。
- 样本仅来自 7 个数据包、5 条源检测，且包内无独立真值标签，不能给出准确率结论。
- 原始 WXT 压缩包不入库；脚本通过 --source 读取，逐行明细写入 wxt_package_rows.csv。
