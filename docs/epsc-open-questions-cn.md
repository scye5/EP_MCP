# 向 EPSC 待确认清单（WXT 源表与告警口径）

用途：向 Einstein Probe Science Center 确认 WXT 源表字段口径，解除 Demo C 中 `confidence: null` 的阻塞项并支撑真实数据接入。依据 `wxt_so_2026-11-16_2026-11-19(1).csv`（1236 行、45 列、60 个 obs_id，2026-11-19 整理）与 [EP 数据契约](EP_DATA_CONTRACT.md)、`contracts/ep-source-observation-inventory-v1.2.json`。

提交渠道：EP Helpdesk <https://ep.bao.ac.cn/ep/cms/helpdesk>；邮箱 `ep@bao.ac.cn`；可另向 GCN 署名中的云南天文台 EP 团队成员口头核对。

## P0 阻塞匹配与判决

在 P0 回复前，真实记录一律以 `ScreeningLocalization.confidence = null` 入库，匹配层输出 `confidence_undetermined`，判决层强制 `insufficient`（预期行为）。

| 编号 | 待确认问题 | 现有依据 / 观察 | 确认后落点 |
| --- | --- | --- | --- |
| A1 | `pos_err` 的置信水平与误差定义：是否 90% C.L.、是否含统计+系统、误差分布是否圆对称（是否 r90 半径） | 源表 `pos_err` 范围 1.81–3.56′，中位 2.62′；**已确认（2026-12-23）：90% 包含半径，单位角分**；是否含系统项与圆对称仍待确认。GCN 告警模板写 3′ in radius (90% C.L. statistical and systematic) | `ScreeningLocalization.confidence`（确认值 0.90）；`error_kind` |
| A2 | `pos_err` 的单位以哪个接口为准：CSV 源表按角分可自洽（`r_sep` 96.5% 落在 60×`pos_err` 内，中位差 0.00″）；`NotebookQuickToolSO` 契约写角秒且“上游已乘 60 并保留三位小数” | 两种表述并存，导入层无法决定是否 ×60 | `ScreeningLocalization.radius_arcsec` 换算 |
| A3 | `pos_err` 与信噪比的标定关系：是否有解析公式或查表；GCN 固定 3′ 与逐源 `pos_err` 是什么关系（3′ 是上限、含系统项，还是低信噪比取值） | 实测与 `significance` 相关 −0.56：SNR 5–6 中位 2.88′，SNR>50 约 1.82′，有约 1.8′ 的下限 | 是否在 `crossmatch` 引入系统误差下限 `sigma_sys` |
| A4 | `flux` 的能段与物理量：0.5–4.0 keV 还是科学默认推断的 0.1–6.0 keV；单位 erg/cm²/s 的量纲约定；是否去吸收、是否经 PSF 孔径与曝光修正；是否与 GCN 通量同口径；`significance` 的 σ 约定、是否含多像素搜索的 trials 惩罚 | `docs/EP_DATA_CONTRACT.md` 记录能段为推断值；`flux` 中位 3.61e-11、最大 1.63e-8，`significance` 中位 7.18、最大 260 | `XRayProperties.flux_erg_cm2_s`、`band_low_kev`、`band_high_kev`、F01 |
| A5 | 源表是否随源提供硬度比（如 (2–4 keV)/(0.5–2 keV)）或能道计数；若无，官方硬度产品从哪里取 | 源表中无硬度列；GCN 告警仅有描述性光变与部分光子指数 | `XRayProperties.hardness_ratio`、F02、X02 |

## P1 字段语义

| 编号 | 待确认问题 | 现有依据 / 观察 | 确认后落点 |
| --- | --- | --- | --- |
| B1 | `frac_flux`、`known_flux`、`ratio_flux` 的精确含义与公式（参考样本、时间窗口、百分比区间） | 契约中三者均为 unknown；`frac_flux` 在 0–100，未能用 `100*flux/known_flux` 精确复现；128 条 `in_outburst=True` | 历史/光变特征（F09、F10）与真实仓库映射 |
| B2 | `in_outburst`、`first_wxt_detection`、`is_variable`、`n_blocks`、`max_dsigma` 的判定算法与阈值 | 均无文档；`ai_params` 中三者可解析 | `LightCurveSummary`、光变类特征 |
| B3 | `tags` 的完整枚举与生成规则：目前只出现 `known_source`、`stellar_flare`；无标签是否表示新源；`type=source` 是否只导出已证认源 | 1006 条 source 全部有 `simbad_name`，空标签 0 条 | S1 硬规则、对应体为空时的处理 |
| B4 | `r_ra`/`r_dec`/`r_sep` 的来源与关联规则：参考源取自哪个目录、匹配半径算法、是否仅按位置 | 96.5% 的 `r_sep` ≤ `pos_err`×60；`r_sep` 单位已核实为角秒 | 真实对应体对照集与 P_id 校验 |
| B5 | `source_id`、`id`、`version`、`ep_name` 的生命周期：`source_id` 跨 obs 是否稳定为同一物理源、`version` 升级规则、`ep_name` 为何全空、`trigger=telemetry` 含义 | 289 个 `source_id` / 1006 条检测；`ep_name` 全空、`trigger` 全为 telemetry | 源去重、历史触发与 S1 |
| B6 | WXT 暂现源告警的机器可读出口：是否有告警目录、VOEvent 或 GCN Kafka 主题；告警字段是否多于源表（光变描述、光子指数）；新暂现源如何进入源表 | 本次导出不含新源记录 | 真实 `ScreeningRepository` 取数段 |
| B7 | quicklook 数值产品：`lc_url`、`spectrum_url` 目前返回 GIF，是否存在对应数值表（光变、能谱）；WXT 光变曲线、硬度比、持续时标的官方产品定义、字段与单位；公开时间表 | 页面 `wxt_source_candidate` 302 跳登录 | `LightCurveSummary`、F02/F03/F10 |
| B8 | AI 相关字段（`ai_classification`、`ai_prob`、`ai_params`、`agent_analysis`、`ai_quicklook_alert`）的模型版本、标定与可用性：能否用于科学筛选，还是仅供审阅 | `ai_prob` 标定未知 | 真实仓库中仅作 review evidence |

## P2 数据访问与政策

| 编号 | 待确认问题 |
| --- | --- |
| C1 | 本表 60 个 obs（11-16 至 11-18）是否覆盖全部公开 obs；ToO 6 个月 / 常规 12 个月保护期如何影响源表导出；NADC、NSSDC、EPSA 的权威性与数据级别差异 |
| C2 | 45 列是否有官方字段字典；`NotebookQuickToolSO` 的 17 属性与源表 45 列是否同一数据模型 |
| C3 | 数据引用、许可与再分发口径（论文与公开代码仓） |
| C4 | 字段缺失、错误关联的反馈渠道 |

## 回复后在代码中的落点

| 回复内容 | 修改位置 |
| --- | --- |
| A1、A2 | 导入层写入 `ScreeningLocalization`（`radius_arcsec`、`confidence`、`error_kind`）；真实记录不再是 `confidence_undetermined` |
| A3 | `demo_c_rules.yaml` 的 `crossmatch` 节与 `services/crossmatch.py` 的系统误差项 |
| A4 | `XRayProperties` 与 F01；`demo_c_rules.yaml` 的 `feature_config.optical_zero_flux_erg_cm2_s` 是否按 WXT 能段重算 |
| A5、B1、B2、B7 | 特征 F02、F03、F09、F10 与 `LightCurveSummary` 的真实字段映射 |
| B3、B4、B5 | 硬规则 S1 与真实 `ScreeningRepository`（对应体、源去重、历史触发） |
| B6、B8、C1–C4 | 真实取数段与文档 `data_sources-cn.md`、`limitations-cn.md` |

## 可直接发送的邮件草稿

Subject: EP-WXT source list export: pos_err confidence level, flux band, and numeric products

Dear EP Science Center,

We are developing a candidate-screening pipeline for EP-WXT Galactic transients using the public WXT source list export (wxt_so_2026-11-16_2026-11-19, 1236 rows, 45 columns, 60 obs_ids). We have a few questions about the field definitions that block our counterpart-matching and rule calibration:

1. `pos_err`: what confidence level does it represent (e.g. 90% C.L.), does it include both statistical and systematic terms, and is it a circular (r90) radius? How does it relate to the fixed 3 arcmin radius quoted in GCN circulars? We measure a median of 2.62 arcmin (range 1.81–3.56) and a correlation of -0.56 with `significance`. Is the unit arcmin in the CSV export and arcsec in the TDIC quick-tool serializer (which mentions multiplying by 60)?
2. `flux` and `significance`: which energy band is `flux` integrated over (0.5–4.0 keV or 0.1–6.0 keV)? Is it corrected for absorption, aperture/PSF losses, and exposure? What is the sigma convention for `significance` and does it include a trials penalty?
3. Is a hardness ratio or band-resolved count product available per source?
4. What are the exact definitions of `frac_flux`, `known_flux`, `ratio_flux`, and `in_outburst`?
5. `tags`: is there a complete list of values, and does an empty `tags` field mean a new (unmatched) source? The 17 Nov export contains only known_source and stellar_flare.
6. Are there machine-readable alert feeds (catalogue/API/VOEvent/GCN Kafka) for WXT transients, and numerical light-curve/spectrum products behind the quicklook GIF URLs?
7. Is there an official data dictionary for the 45 source-list columns, and what are the citation/redistribution terms?

Thank you very much for your help.

Best regards,
[ name / affiliation / contact ]
