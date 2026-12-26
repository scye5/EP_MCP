# Demo C 完成度与缺口审计（规则 0.2，真实 WXT 源表）

- 生成时间：2026-12-26T10:48:45.300338+00:00；数据：真实 WXT 源表 1006 行（非合成）
- 口径：`confidence=0.90`、示意密度 `100 deg⁻²`（补值对照）；规则 0.2 要求 S1–S3 仅在 `reliable_unique` 时触发
- 结论：XRB 与 CV 两类期望标签目前全部未命中；这是**输入缺口**，不是链路故障。真实表当前只能证明链路自洽与保守拒判，不能宣称真实分类准确率。

## 1. 按类别审计（XRB / CV 优先）

| 类别 | 行数 | 期望标签 | 实际标签 | 匹配判定 | 硬规则 | 期望命中 |
| --- | --- | --- | --- | --- | --- | --- |
| XRB | 140 | known-XRB×140 | insufficient×140 | ambiguous×31, no_counterpart×1, p_chance_too_high×108 | -×31, S4×109 | 0/140 |
| CV | 14 | known-CV×14 | insufficient×14 | no_counterpart×1, p_chance_too_high×13 | S4×14 | 0/14 |
| Star | 344 | -×157, excluded-flare×187 | insufficient×344 | no_counterpart×8, p_chance_too_high×336 | S4×344 | 0/187 |
| AGN | 222 | excluded-AGN×222 | insufficient×222 | ambiguous×1, no_counterpart×2, p_chance_too_high×219 | -×1, S4×221 | 0/222 |
| Cluster of Galaxies | 106 | -×106 | insufficient×106 | ambiguous×4, no_counterpart×2, p_chance_too_high×100 | -×4, S4×102 | 0/0 |
| SNR | 92 | -×92 | insufficient×92 | ambiguous×54, no_counterpart×3, p_chance_too_high×35 | -×56, S4×36 | 0/0 |
| Unverified | 49 | -×49 | insufficient×49 | no_counterpart×47, p_chance_too_high×2 | S4×49 | 0/0 |
| Galaxy | 23 | -×23 | insufficient×23 | p_chance_too_high×23 | S4×23 | 0/0 |
| Pulsar | 13 | -×13 | insufficient×13 | p_chance_too_high×13 | S4×13 | 0/0 |
| Nova | 2 | -×2 | insufficient×2 | p_chance_too_high×2 | S4×2 | 0/0 |
| Unclassified | 1 | -×1 | insufficient×1 | p_chance_too_high×1 | S4×1 | 0/0 |

XRB 与 CV 两类合计的 `reliable_unique` 行数为 0，因此 S1 不会触发，known-XRB / known-CV 标签均为 0。

## 2. 定位残差内部一致性诊断（非独立标定）

- 有参考对应体的行：947；θ 中位 56.4″、90% 分位 126.1″、最大 209.0″。
- q = θ / pos_err：中位 0.368、90% 分位 0.765、95% 分位 0.924、最大 1.667。
- 包含比例：`theta_le_1.0x_pos_err` = 96.5%、`theta_le_2.0x_pos_err` = 100.0%、`theta_le_3.0x_pos_err` = 100.0%。
- 若 `pos_err` 确为 90% 包含半径（σ_ep = pos_err / 2.146），则 q = θ / pos_err 的 90% 分位应接近 1.0；实测 q90 = 0.765 < 1.0，按此口径无需额外系统项（解析估计 0.0″；规则默认 `sigma_sys=0.2″`）。这提示 `pos_err` 作为 90% 半径偏保守，但因参考对应体来自同一管线且 r_sep 有上限，仅作内部一致性参考。

| 分层 | 行数 | q 中位 | q90 | q≤1 比例 |
| --- | --- | --- | --- | --- |
| pos_err Q1 smallest | 236 | 0.298 | 0.638 | 97.0% |
| pos_err Q2 | 237 | 0.366 | 0.718 | 97.5% |
| pos_err Q3 | 237 | 0.395 | 0.777 | 97.5% |
| pos_err Q4 largest | 237 | 0.428 | 0.833 | 94.1% |
| |b| < 15 deg | 380 | 0.341 | 0.734 | 96.6% |
| |b| >= 15 deg | 567 | 0.381 | 0.775 | 96.5% |

**限制**：Internal consistency only: reference counterparts are produced by the same EP source-table pipeline as the WXT positions, and r_sep is bounded (<= ~210 arcsec here), so containment fractions are selection-biased. Not an independent WXT pos_err calibration.

## 3. 局地密度单点实测（示意值的量级问题）

- 2026-12-26 经 Gaia EDR3 (gaiaedr3.gaia_source via ESA Gaia TAP) 在 (350.858, 58.811) 半径 0.282°（约 0.25 deg²）内检索 `G ≤ 21.0`：**10555 个源，面密度 42248.4 deg⁻²**，约为当前示意密度 100 deg⁻² 的 422 倍。
- 这只是一个点，不能代表全样本；但足以说明：用示意密度做的匹配判定不能外推为真实性能。在 WXT 定位误差 1.8–3.6′ 下，真实光学对应体密度使 `p_chance` 远高于 0.5，位置单独不足以唯一证认，必须依赖 FXT 精定位或多波段信息。

## 4. 缺口清单与补齐顺序

| ID | 缺口 | 当前状态 | 补齐动作 | 优先级 |
| --- | --- | --- | --- | --- |
| G1 | 对应体 Gaia G 星等（用于 LR / P_id） | 缺失：参考对应体只有位置与 SIMBAD 分类，crossmatch 在 magnitude=None 时不能算 P_id，永远到不了 reliable_unique | 按 r_ra/r_dec 做 Gaia EDR3 锥检索补 G 星等并留存 source_id/检索时间；240 个唯一对应体坐标，可按缓存批量补齐 | 高 |
| G2 | 逐场实测局地源密度（替代 100 deg^-2 示意值） | 缺失：单点 Gaia EDR3 锥检实测 0.25 deg^2 内 G<=21 有 10555 源，约 42220 deg^-2，比示意值高约 420 倍 | 确定与星等先验一致的光学对应体密度口径（如 G 15-21）后逐场实测；注意 WXT 误差 1.8-3.6' 在真实密度下 p_chance 必然很高 | 高 |
| G3 | 独立真值表（非源表 category 同源） | 缺失：现有 evaluation_cases 由 category/classification/tags 推导，与 as_reported 参考对应体同源，不是独立真值 | 用 SIMBAD cone search 生成 truth_table_simbad.csv，再跑 demo_c_preregistered_eval.py --truth-table | 高 |
| G4 | WXT 误差口径与系统项（sigma_sys、圆对称） | 已确认 confidence=0.90、pos_err 单位角分；sigma_sys=0.2" 仍为规则默认假设，圆对称只能声明 | 用 WXT 表内部重复检测或同期 WXT-FXT 交叉配对做外部标定；本脚本仅给内部径向一致性诊断 | 中 |
| G5 | X 射线硬度、光变、能谱与多波段特征 | 缺失：真实源表只有 flux 与 significance，F02/F03/F04-F08 多数为空；7 个 WXT 包仅给出 5 条检测的硬度比 | 接入 WXT/FXT 产品包与 AllWISE/LAMOST 等已有 MCP，按特征逐项补；在补齐前不要用计分项宣称分类能力 | 中 |
| G6 | 同期 WXT 源表（12-20 至 12-22） | 缺失：现有 4 个 FXT obs 的事件表与 3 个 obs 的官方 FXT 源表已就位，WXT 误差标定脚本已就绪但匹配 0 对 | 下载覆盖北京时间 2026-12-21 至 12-22 的 WXT 源表后运行 examples/wxt_error_calibration.py | 中 |
| G7 | 线上部署副本与结题材料 | 线上 EP_MCP_web_2026-12-22_v2 仍为规则 0.1；技术报告与课程汇报未动笔 | 同步规则 0.2 后重新发布；以本报告口径撰写技术报告与课程汇报 | 高 |

## 5. 怎么用这份报告

- 对结题：Demo C 的规则引擎、MCP 接口、评测与复现链路已完成；真实表结果应写为“保守拒判 + 逐项列出缺失输入”，不要写准确率。
- 补齐顺序：先 G1/G2/G3 与 G7（Gaia 星等、实测密度、独立真值表、线上同步与技术报告），再 G4/G5/G6。
- 复现命令：

```bash
.venv/Scripts/python.exe examples/demo_c_gap_audit.py --csv "../wxt_so_2026-11-16_2026-11-19(2).csv"
```
