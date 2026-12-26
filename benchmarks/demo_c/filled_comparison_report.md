# Demo C 补值假设对照（真实 WXT 源表）

- 源表：`wxt_so_2026-11-16_2026-11-19(2).csv`（总 1236 行；type=source 1006 行，60 个 obs_id）
- 规则版本：`0.2`；数据：`synthetic=false`
- 入口：MCP screen_ep_candidates (in-memory session, custom real-data repository)
- 补值假设：`pos_err`（角分）视为包含概率 0.9 的误差半径，即 `confidence=0.9`；局地源密度取 `100 deg⁻²`
- 注意：假设情景：局地源密度由脚本代入（示意值）；confidence 采用已确认口径 0.90（pos_err 单位为角分，为 90% 包含半径，由 EP 侧确认）；不是实测密度、不是准确率。

## 1. 补值前后对照

| 视图 | 口径 | 标签分布 | 匹配判定 | 硬规则 | 期望命中 | 有类型标签行数 |
| --- | --- | --- | --- | --- | --- | --- |
| as_reported | 原样（confidence=null，密度=null） | insufficient×1006 | confidence_undetermined×1006 | none×1006 | 0/563 | 0 |
| as_reported | 补值（confidence=0.9，密度=100 deg⁻²） | insufficient×1006 | ambiguous×90, no_counterpart×64, p_chance_too_high×852 | S4×914, none×92 | 0/563 | 0 |
| blind | 原样（confidence=null，密度=null） | insufficient×1006 | confidence_undetermined×1006 | none×1006 | 0/563 | 0 |
| blind | 补值（confidence=0.9，密度=100 deg⁻²） | insufficient×1006 | no_counterpart×1006 | S4×914, none×92 | 0/563 | 0 |

## 2. 补值后分组（as_reported）

| 源表分组 | 行数 | 源表期望标签 | 实际标签分布 | 期望命中 |
| --- | --- | --- | --- | --- |
| 源表 category=XRB | 140 | known-XRB | insufficient×140 | 0/140 |
| 源表 category=CV | 14 | known-CV | insufficient×14 | 0/14 |
| 源表 category=AGN | 222 | excluded-AGN | insufficient×222 | 0/222 |
| 源表 tags 含 stellar_flare | 187 | excluded-flare | insufficient×187 | 0/187 |
| 源表无类型标签（Star/SNR/Cluster/... 非耀发） | 443 | 无（不参与打分） | insufficient×443 | - |

## 3. 三个文献验证源在真实表内的重算结果（补值后）

| 源 | 表内行数 | obs 数 | pos_err（′） | flux（erg/cm²/s） | 显著性 | category/classification | 原样模式标签 | 盲筛标签 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| AT 2019wey | 19 | 19 | 1.98–2.43 | 1.64e-10–4.06e-10 | 9.004–33.005 | XRB / LMXB | insufficient×19 | insufficient×19 |
| X Per | 19 | 19 | 2.32–3.04 | 1.66e-11–7.21e-11 | 5.56–13.636 | XRB / HMXB | insufficient×19 | insufficient×19 |
| EP240309a | 0 | - | - | - | - | - | - | - |

## 4. 发现

- as_reported：confidence=null 时标签分布为 insufficient×1006；补值后变为 insufficient×1006，有类型标签 0 行。
- 补值后 as_reported 匹配判定为 ambiguous×90, no_counterpart×64, p_chance_too_high×852，硬规则命中 S4×914, none×92；规则 0.2 要求 S1-S3 仅在匹配判定为 reliable_unique 时触发、非 reliable_unique 不进入计分，因此匹配判定为 ambiguous 或 p_chance_too_high 的行给出非 insufficient 标签的数量为 0 行。
- 有表内期望的 563 行中命中 0 行；该期望取自源表 category/classification/tags，与 as_reported 的参考对应体同源，不是独立真值，因此只说明链路自洽，不能当作真实准确率。
- blind：补值后仍为 1006 行全 insufficient、匹配判定 no_counterpart×1006；盲筛剥去参考对应体，源表自身没有 Gaia/AllWISE/LAMOST 对应体可匹配。
- 本报告只跑了一组值（confidence=0.9（已确认），密度=100 deg⁻²（示意））；不同包含概率与密度的影响见 containment_assumption_report。

## 5. 限制

- confidence=0.90 为已确认口径（pos_err 为角分、90% 包含半径）；局地源密度由脚本代入的示意值，非实测，需逐场实测；本报告不是准确率。
- 源表期望标签由 category/classification/tags 推出，与 as_reported 参考对应体同源，不是独立真值；盲筛已剥离这些字段。
- 源表无硬度、数值光变与光谱；即使补上 confidence/密度，blind 视图也缺少 XRB-like/CV-like 计分所需特征。
- 本报告 density 只跑一组示意值；不同密度与包含概率的影响见 containment_assumption_report，独立真值评测见 demo_c_preregistered_eval.py。
- 原始 CSV 不入库；脚本通过 --csv 读取，逐行明细写入 filled_comparison_rows.csv。
