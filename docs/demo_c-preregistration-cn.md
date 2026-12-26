# Demo C 预注册评测协议（真实 WXT 源表）

版本：`prereg-v1`，冻结日期 2026-12-22。适用对象：用 EP WXT 源表（`type=source` 行）检验 Demo C 在真实数据上的候选筛选与排序能力。本协议在查看真实对照结果之前写定；后续任何指标定义、真值口径、阈值或样本范围的改动都必须升版本并记录原因。

## 1. 要回答的问题

1. 在已知包含概率与实测局地密度的条件下，Demo C 能否把已由 SIMBAD/文献确认的 XRB、CV 排到候选列表前列（排序能力）？
2. 在剥离一切已知标签的盲筛视角下，规则能否在可接受的误报代价下给出 `XRB-like`、`CV-like` 或诚实拒判 `insufficient`？
3. 规则对定位半径、匹配阈值、计分阈值的扰动是否稳定？

合成集 28/30（规则 0.2 下 93.33%；0.1 时 30/30）、任务集 100% 与协议测试都**不是**上述问题的证据；它们只证明实现与规则自洽。

## 2. 运行前必须固定的输入

- 源表：EP 数据中心 WXT 源表 CSV，仅取 `type=source` 行，按 `src_name` 去重；`pos_err`（角分）换算为 `radius_arcsec = pos_err * 60`。
- `confidence`：`pos_err` 的包含概率，已于 2026-12-23 确认为 0.90（单位为角分，90% 包含半径），作为标量输入；另行核对是否含系统项与圆对称假设，不得按行或按显著性调参。
- `local_density_per_deg2`：逐场实测的局地源密度（含星等极限），作为标量输入；缺失不得填 0。
- 规则：仓库 `demo_c_rules.yaml` 当前版本，评测前记录 SHA256；跑完不得据结果改阈值，改动须新版本并重跑全套。
- 真值表：独立 CSV，列为 `candidate_id`（= `src_name`）、`truth_type`（`XRB`、`CV`、`AGN`、`flare`、`other`）、可选 `source_key`（同一物理源的聚合键，如 SIMBAD main id）、`truth_basis`（文献或星表依据）。真值必须来自 SIMBAD 分类、期刊文献与光谱证认，**不得**用源表的 `category`、`classification`、`tags` 或 `simbad_name` 反推；`candidate_id` 必须在源表中存在且唯一。

真值到 Demo C 标签的映射：

| truth_type | 盲筛（主分析） | 原样视角（次分析） |
| --- | --- | --- |
| `XRB` | `XRB-like` | `known-XRB` |
| `CV` | `CV-like` | `known-CV` |
| `AGN` | `excluded-AGN` | `excluded-AGN` |
| `flare` | `excluded-flare` | `excluded-flare` |
| `other` | `insufficient` | `insufficient` |

## 3. 分析单位与视角

- **主分析：盲筛 + 源级。** 盲筛剥离 `tags`、`simbad_name`、`category`、`classification`、参考对应体坐标与 `flare_hit`，只留位置、`pos_err`、`flux`、`significance`、`obs_time`；源级按真值表 `source_key` 分组，同一源多行取多数标签，平票取 `rank_score` 最高的行。同一源多行高度相关，不能当作独立样本。
- **次分析：盲筛 + 行级**，用于与逐行明细核对。
- **机制对照：原样视角（`as_reported`）**，仅用于检查 S1/S2/S3 通路是否按设计触发，不作为科学能力指标。
- 未出现在真值表中的行记为 `unverified`：不计入准确率、混淆矩阵与每类 P/R，但计入 `typed_coverage` 与 `abstention` 的分母（操作指标面对全部行）。
- 同一 `source_key` 内真值标签不一致时，该源排除在源级指标之外并记录在 `truth_conflict_sources`。

## 4. 指标定义

对真值表覆盖的 verified 样本计算：

- 每类（真值标签 `c`）：`precision = TP/(TP+FP)`、`recall = TP/(TP+FN)`、`F1`，给出 Wilson 95% 区间；分母为 0 时记 `null`，不记 0。
- 准确率 `accuracy = correct/n`（行级与源级各一份），附 Wilson 95% 区间。
- `confusion`：行是真值标签、列是预测标签。
- 操作指标（分母为全部 `type=source` 行）：`typed_coverage` = 预测标签属于 {`XRB-like`, `CV-like`, `ambiguous-type`, `known-XRB`, `known-CV`} 的行占比；`abstention` = `insufficient` 行占比。
- 排序指标（行级，按 `rank_score` 降序、`rank_score` 为空排最后、同分按 `candidate_id`）：`positive_precision@k`（k=10/20/50）= 前 k 行中真值为 XRB 或 CV 的占比，未验证行按不相关计，分母取 `min(k, 总行数)`；`typed_precision@k` = 前 k 行中有类型标签的行内，预测等于真值的占比。
- 基线：verified 行上的全判 `insufficient` 准确率、多数类准确率。

## 5. 结果判定规则

- 盲筛源级 `XRB-like` 或 `CV-like` 的 recall 95% 区间下限若为 0（即该类命中 0 个），结论只能写“未检出”；不得以其他指标代替。
- 任何类的独立源数 < 10 时只报个数与区间，不得报单一百分比或声称“准确率 ≥ X%”。
- 报告必须同时给出 `typed_coverage` 与 `abstention`：高拒判下的高精度不能等同于筛选能力。
- 若 `positive_precision@k` 不高于类先验（verified 中 XRB+CV 的占比），不得宣称排序有效。
- 原样视角的命中只作 S1/S2 机制证据，不进入主结论。
- 未跑完本协议全部主指标前，不得对外给出真实数据上的准确率数字。

## 6. 预设敏感性与稳健性检查

- 定位口径：`confidence=0.90` 为已确认口径；0.68 / 0.95 仅作口径敏感性对照。
- 局地密度：10 / 100 / 1000 deg⁻²（示意值；真实分析用实测值）。
- 规则扰动：定位半径缩放、`k_match`、`sigma_sys_arcsec`、`p_chance_max`、`p_id_reliable` 与计分阈值逐项单参数扰动，报告标签翻转率与指标变化。
- 置换对照：在合成集上做标签置换与对应体错排；真实集上如需置换检验，只在冻结真值后执行并记录种子。

## 7. 复现与报告

- 运行脚本：`examples/demo_c_preregistered_eval.py --csv <源表> --truth-table <真值表> --view blind --confidence <EPSC值> --density <实测值>`；原样视角另跑 `--view as_reported`，输出文件名前缀不同。
- 报告自动记录源表与真值表 SHA256、规则版本、参数、指标定义说明；报告不含时间戳，相同输入应逐字节复现。
- 配套检查：`demo_c_reproducibility.py`（两次运行逐字节一致）、`demo_c_permutation_control.py`（合成集置换对照）、`demo_c_sensitivity.py`（阈值敏感性）、`demo_c_containment_assumption.py`（口径假设实验）。

## 8. 已声明的边界

- WXT 定位 1–3′ 在典型星场常无法唯一证认对应体；匹配退化为候选列表或 `insufficient` 是预期行为，不是程序错误。
- 源表缺硬度、数值光变、光谱与局地密度；即使填入 `confidence`，盲筛也不能产生完整的 `XRB-like`/`CV-like` 计分证据，除非外部特征补齐。
- 本协议不改变规则权重与阈值；它只规定在什么条件下、用什么口径，把 Demo C 的输出与真值比较。

## 9. 变更记录

- `prereg-v1`（2026-12-22）：首版，冻结指标、映射、主次视角与判定规则；配套脚本与测试同日加入。
