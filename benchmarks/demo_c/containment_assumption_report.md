# Demo C 包含概率与密度假设实验（真实 WXT 源表）

- 源表：`wxt_so_2026-11-16_2026-11-19(2).csv`；type=source 1006 行；唯一 obs_id 60 个；有参考位置 r_ra/r_dec 的行 372（仅 XRB/CV/AGN 子集）
- 规则版本：`0.2`；数据：`synthetic=false`
- 假设：`pos_err` 为包含概率 [0.68, 0.9, 0.95] 的半径；局地源密度取 [10.0, 100.0, 1000.0] deg⁻²
- 注意：敏感性网格：confidence=0.90 为已确认口径（pos_err 为角分、90% 包含半径），其余包含概率与全部局地密度为脚本代入的对照值；不是实测密度、不是准确率。

## 1. confidence=null 基线

| 视图 | 标签分布 | 匹配判定 | 硬规则 |
| --- | --- | --- | --- |
| as_reported | insufficient×1006 | confidence_undetermined×1006 | none×1006 |
| blind | insufficient×1006 | confidence_undetermined×1006 | none×1006 |

## 2. 模式 A 假设情景（保留参考对应体与 SIMBAD 分类）

| 包含概率 | 密度 (deg⁻²) | 标签分布 | 匹配判定 | 有表内期望的命中 |
| --- | --- | --- | --- | --- |
| 0.68 | 10 | insufficient×1006 | ambiguous×947, no_counterpart×59 | 0/563 |
| 0.68 | 100 | insufficient×1006 | no_counterpart×59, p_chance_too_high×947 | 0/563 |
| 0.68 | 1000 | insufficient×1006 | no_counterpart×59, p_chance_too_high×947 | 0/563 |
| 0.90 | 10 | insufficient×1006 | ambiguous×942, no_counterpart×64 | 0/563 |
| 0.90 | 100 | insufficient×1006 | ambiguous×90, no_counterpart×64, p_chance_too_high×852 | 0/563 |
| 0.90 | 1000 | insufficient×1006 | no_counterpart×64, p_chance_too_high×942 | 0/563 |
| 0.95 | 10 | insufficient×1006 | ambiguous×939, no_counterpart×67 | 0/563 |
| 0.95 | 100 | insufficient×1006 | ambiguous×215, no_counterpart×67, p_chance_too_high×724 | 0/563 |
| 0.95 | 1000 | insufficient×1006 | no_counterpart×67, p_chance_too_high×939 | 0/563 |

## 3. 模式 B 假设情景（盲筛）

| 包含概率 | 密度 (deg⁻²) | 标签分布 | 匹配判定 | 有表内期望的命中 |
| --- | --- | --- | --- | --- |
| 0.68 | 10 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.68 | 100 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.68 | 1000 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.90 | 10 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.90 | 100 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.90 | 1000 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.95 | 10 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.95 | 100 | insufficient×1006 | no_counterpart×1006 | 0/563 |
| 0.95 | 1000 | insufficient×1006 | no_counterpart×1006 | 0/563 |

## 4. 发现

- 规则 0.2 的匹配质量门槛下，硬规则 S1-S3 仅在匹配判定为 reliable_unique 时触发、非 reliable_unique 不进入计分；as_reported 在 9 个假设情景中出现 1 种标签分布，与原 confidence=null 基线（{'insufficient': 1006}）一致。
- blind 视图在全部假设情景下仍为 1006 条 insufficient、匹配判定全部为 no_counterpart：盲筛剥去了参考对应体，源表本身没有 Gaia/AllWISE/LAMOST 对应体可匹配。
- as_reported 的匹配判定随密度与包含概率假设显著变化：同一份参考对应体位置，在稀疏密度下多为 ambiguous，在密集场下大量转为 p_chance_too_high；说明 P_chance 门槛与局地源密度是真实数据能否可靠匹配的关键输入。

## 5. 限制

- confidence=0.90 为已确认口径；0.68/0.95 与局地密度 10/100/1000 deg^-2 为敏感性对照值，真实密度需逐场实测。
- 参考对应体仅由 r_ra/r_dec 与 simbad 分类构成，没有 Gaia 星等；似然比 LR 与 P_id 无法计算，匹配判定只在 no_counterpart、ambiguous、p_chance_too_high 之间变化。
- 结果直接调用 ScreeningService，未经过 MCP；MCP 通路在 real_comparison 与预注册评测脚本中验证。
- 源表仅有 flux，无硬度、数值光变与光谱，因此即使补上 confidence 与密度，盲筛也不可能进入 XRB-like/CV-like 计分。
- as_reported 的精确率对照基于源表自身 category/classification/tags 反推，不是独立真值。
