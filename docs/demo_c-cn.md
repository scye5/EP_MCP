# Demo C：EP 银河系暂现源候选筛选

本文说明 `screen_ep_candidates` 对应的 Demo C 实现：以 EP 软 X 射线载荷 WXT（0.5–4 keV）为唯一数据源，从 WXT 暂现源告警出发，经贝叶斯对应体匹配、证据特征提取与可解释规则判决，输出 `XRB-like`、`CV-like` 等标签、证据链、缺失项与排序。FXT 不进入主流程，`ScreeningCandidate` 不再接受 FXT 定位。当前版本（`demo-c-v1`，规则 `0.1`，数据集 `1.1`）的数据源为内置 WXT-only 合成评测集，**不是真实 EP 观测结果**。

## 1. 目标与边界

- 输入：一条 WXT 告警的位置、误差半径与包含概率、WXT 通量/硬度/光变/持续时标，以及误差圆内的多波段对应体（Gaia、AllWISE、LAMOST、SIMBAD、VSX、高能历史、光学时变）。
- 输出：候选标签（8 类）、档位（tier）、类型得分与完整度、正反证据、缺失证据、推荐动作，以及全数据集排名。
- 不做的事：不判定轨道/能谱模型，不替代人工核查，不对没有可靠对应体的源强行给出 XRB/CV 类型。
- 运行约束：只读、确定性（同一输入与规则版本输出一致）、单条候选毫秒级。

## 2. 代码结构

| 模块 | 职责 |
| --- | --- |
| `src/ep_mcp/models/screening.py` | 输入、特征、匹配、判决、档案与报告的数据契约 |
| `src/ep_mcp/services/crossmatch.py` | 误差合成、匹配半径、P_chance、LR、P_id 与匹配判定 |
| `src/ep_mcp/services/screening_evidence.py` | 从候选与匹配结果构建 F00–F12 特征 |
| `src/ep_mcp/services/rule_engine.py` | 规则书模型、三值逻辑条件求值、计分与硬规则判决 |
| `src/ep_mcp/services/data/demo_c_rules.yaml` | 规则书 v0.1（阈值、权重、理由、文献/方案出处） |
| `src/ep_mcp/services/screening.py` | 仓库协议 `ScreeningRepository`、fixture 仓库、流水线编排、排序与证据行 |
| `src/ep_mcp/services/screening_evaluation.py` | 评测指标与最近邻基线 |
| `src/ep_mcp/services/data/demo_c_cases.json` | 30 条合成评测案例（含期望标签与期望对应体） |
| `src/ep_mcp/tools/{schemas,operations,registration}.py`、`server.py` | MCP 工具 `screen_ep_candidates` 的接入 |
| `examples/screen_demo_c.py` | 命令行运行筛选并输出 Markdown 表与 JSON |
| `examples/evaluate_demo_c.py` | 命令行运行评测并生成 `benchmarks/demo_c/` 报告 |
| `tests/science/test_crossmatch.py`、`test_rule_engine.py`、`tests/integration/test_screen_tool.py` | 公式、规则语义与 MCP 调用测试 |

## 3. 流水线

### 3.1 基线定位

匹配基线只有 WXT 告警定位 `localization`，`base_source` 恒为 `WXT`。工程约定 WXT 半径取 210″（3.5′），其包含概率尚未有官方定论，因此要求每条记录显式给出 `confidence`；无法给出时写 `null`，表示**未定**，代码不得用默认值替代。合成数据集按 0.90 处理，仅为暂定值；EP 数据中心的 WXT 源表只给 `pos_err`（角分，未注明置信水平），由该表导入的记录 `confidence` 记 `null`。X 射线能段固定为 WXT 的 0.5–4 keV，硬度比定义为 (2–4 keV)/(0.5–2 keV)。

WXT 误差尺度直接决定匹配行为：半径 210″、`confidence = 0.9` 时 `sigma_EP ≈ 97.9″`，`r_match = 3 sigma_tot ≈ 294″`，对应圆面积约 0.0209 deg²。按 `P_chance = 1 - exp(-pi r^2 n)`，只有局地源密度 `n` 低于约 33 deg⁻² 时 P_chance 才不超过 0.5。因此高银纬稀疏场可以做对应体识别，银面密集场必然落入 `p_chance_too_high` 并由 S4 拒判，这是 WXT 单载荷的真实边界，不是参数缺陷。

**包含概率未定时的行为。** `confidence = null` 时不换算 `sigma_EP`，不计算 `match_radius`、`P_chance` 与 `P_id`，也不做任何对应体匹配；`crossmatch.decision` 记为 `confidence_undetermined`，`sigma_ep_arcsec`、`match_radius_arcsec`、`p_chance` 均为 `null`，F00 的 `p_chance` 缺失。判决层在硬规则之后遇到该状态直接判 `insufficient`，理由写明“定位包含概率未定”，建议动作 `obtain_missing_data`。待官方口径确认后填入 `confidence` 即可恢复匹配。

### 3.2 贝叶斯交叉匹配

对每个对应体计算位置与星等相关的似然比，再与随机背景假设（LR = 1）归一化得到 P_id。

```
sigma_EP   = r / sqrt(-2 ln(1 - confidence))
sigma_tot  = sqrt(sigma_EP^2 + sigma_sys^2)
r_match    = k_match * sigma_tot
P_chance   = 1 - exp(-pi * r_match^2 * n)            # r_match 单位换算为度
LR(m, d)   = q(m) / (2 pi sigma_tot^2) * exp(-d^2 / (2 sigma_tot^2)) / n(m)
P_id       = LR / (1 + sum_i LR_i)
```

- `sigma_EP` 使用二维圆高斯的包含概率公式。`confidence = 0.9` 时 `sigma_EP = r90 / 2.146`。实施方案草稿中的 `r90 / 1.515` 对应一维 68.3% 置信，两者不可混用；代码按二维通式实现，并在每份档案的 `crossmatch.assumptions` 中写明。
- `q(m)` 为星等先验 N(19.5, 2.5)；`n(m) = n(<= m_lim) / (magnitude_range * 3600^2)`，由局部密度 `n` 均匀分配到 `magnitude_range = 10` 个星等。星等缺失的对应体不计算 LR 与 P_id。
- 默认参数：`sigma_sys = 0.2"`、`k_match = 3`、`P_chance` 上限 0.5、可靠阈值 `P_id >= 0.9`。规则阈值在 WXT-only 改造中未改动，仍为 v0.1 暂定值。

匹配判定顺序：

| 条件 | `crossmatch.decision` | 后续处理 |
| --- | --- | --- |
| 定位 `confidence` 为 `null`（未定） | `confidence_undetermined` | 不计算 σ、P_chance、P_id，不做匹配；判 `insufficient` |
| 匹配半径内无对应体 | `no_counterpart` | 仅当有深度光学上限时可走 X06，否则 S4 判信息不足 |
| `P_chance > 0.5` | `p_chance_too_high` | 硬规则 S4 判信息不足 |
| 最佳 `P_id >= 0.9` 且其他竞争体不超过 1 个 | `reliable_unique` | 以最佳对应体为主证据 |
| 其他 | `ambiguous` | 保留前 3 个候选，评分最高降到 `candidate`，并记 `counterpart_ambiguous` |

### 3.3 证据特征

特征存储为 `features[Fxx][field]`，缺失字段直接省略而不是填默认值。

| 特征 | 内容 | 主要来源 |
| --- | --- | --- |
| F00 | 匹配判定、`p_chance`、是否有光学/红外对应体、光学极限星等、是否达到深度极限（G > 21） | 3.2 节匹配结果、天区上下文 |
| F01 | 去红化 X 射线/光学流量比 `F_X / F_opt`（`F_X = flux / (3.24e-6 * 10^(-0.4 (G - 1.89 E(B-V))))`） | EP 通量、Gaia G、E(B-V) |
| F02 | 硬度比 (2–4 keV)/(0.5–2 keV) | EP 能段计数或通量 |
| F03 | X 射线持续时间（ks）、是否短时标（闪烁或 < 1 天周期） | EP 光变 |
| F04 | 去红化 Gaia BP−RP（`BP-RP - 1.30 E(B-V)`；E(B-V) > 3 时禁用并记 note） | Gaia、E(B-V) |
| F05 | Gaia 视差距离（`distance_kpc = 1 / parallax_mas`，视差信噪比 ≥ 3）与银盘位置（`|b| * d <= 1 kpc`） | Gaia 视差 |
| F06 | AllWISE `W1-W2` 与点源标志 | AllWISE |
| F07 | LAMOST 发射线等值宽 `ew_ha`、`ew_he1`（He I 4471）、`ew_he2`（He II 4686） | LAMOST |
| F08 | LAMOST 光谱型与连续谱类型（OBAF 为 early，GKMC 为 late；缺省可由 `spectype` 推断） | LAMOST |
| F09 | 历史高能源是否匹配及 `flux_ratio = 历史通量 / 本次 X 射线通量` | ROSAT/eROSITA 等历史观测 |
| F10 | 历史光学爆发振幅、持续天数、爆发次数、周期、闪烁 | 光学时域 |
| F11 | 已知分类：`known_class`（XRB/CV/other）、`agn`、`vsx_known_cv` | SIMBAD、VSX |
| F12 | 是否在 EP 耀发表、对应体是否 M 矮星、历史耀发次数 | EP 耀发表、LAMOST/SIMBAD |

### 3.4 规则判决

规则全部写在 `demo_c_rules.yaml`，Python 只负责解释。每条规则带 `rationale`、`caveat` 与 `source`，落入档案的每条证据记录都保留这些字段，可追溯到实施方案章节或文献（如 X01 的 Maccarone 2005 流量比判据、S2/E01 的 Stern et al. 2012 中红外楔形）。

**硬规则（先于计分，命中即返回）**

| 编号 | 条件 | 标签 | 推荐动作 |
| --- | --- | --- | --- |
| S1 | F11 显示对应体已是已知 XRB 或 CV | `known-XRB` / `known-CV` | `review_known_source` |
| S2 | SIMBAD 标为 AGN，或 AllWISE W1−W2 > 0.8 且为点源 | `excluded-AGN` | `exclude` |
| S3 | 在 EP 耀发表中，或 M 矮星对应体有 ≥ 2 次历史耀发 | `excluded-flare` | `exclude` |
| S4 | P_chance > 0.5，或既无光学/红外对应体又无深度光学上限 | `insufficient` | `obtain_missing_data` |

S4 与 X06 的关系：X06 允许“无对应体但有深度非探测”的候选继续计分，因此 S4 只在缺少深度上限时触发。这一点在规则文件中有注释。

**分数规则**

| 编号 | 类型 | 权重 | 条件摘要 |
| --- | --- | --- | --- |
| X01 | XRB | +15 | `F01.ratio > 10` |
| X02 | XRB | +10 | `F02.hardness_ratio > 1` 且 `F03.duration_ks > 1` |
| X03 | XRB | +15 | 历史高能源匹配且 `F09.flux_ratio` 在 0.3–3.0 |
| X04 | XRB | +12 | `F08.continuum == late` 且 `F07.ew_ha > 5` |
| X05 | XRB | +6 | `F05.distance_kpc < 20` 且在银盘内 |
| X06 | XRB | +10 | 无光学/红外对应体但有深度光学上限 |
| X07 | XRB、CV 共用 | +5 | `F06.w1_w2 < 0.8` |
| C01 | CV | +18 | `F07.ew_he2 > 1` 或 `F07.ew_he1 > 1` |
| C02 | CV | +18 | `F10.amplitude_mag > 2` 且爆发持续 3–60 天 |
| C03 | CV | +10 | `F04.bp_rp_dereddened < 0.8` |
| C04 | CV | +8 | `F02.hardness_ratio < 1` |
| C05 | CV | +20 | `F11.vsx_known_cv == true` |
| C06 | CV | +8 | `F03.short_timescale == true` |
| E01 | 排除证据 | −25 | `F06.w1_w2 > 0.8` 且点源 |
| E02 | 排除证据 | −30 | F11 显示 AGN 或 QSO |
| E03 | 排除证据 | −20 | EP 耀发表命中，或 M 矮星多次耀发 |

**三值逻辑与计分**

- 每个条件返回 `true` / `false` / `missing`。`any` 只要有一项 `true` 即 `true`，全部 `false` 才 `false`，否则 `missing`；`all` 只要有一项 `false` 即 `false`，全部 `true` 才 `true`，否则 `missing`。硬规则只接受 `true`。
- 缺失特征不进入分母，也不按“不满足”处理。`missing` 特征涉及的规则被排除，并写入 `missing` 记录（哪个特征、哪些规则、缺哪些字段）。
- 类型得分 `Score = 100 * sum(w_i v_i) / sum(|w_i|)`，求和只覆盖该类型下可评估的规则；`v_i = +1` 表示条件成立，`-1` 表示不成立。X07 同时计入 XRB 与 CV 的分母。E 规则是排除类证据，不进入类型得分分母。
- 完整度 `Completeness = sum(|w_i| 可评估) / sum(|w_i| 全部)`。XRB 总权重 73，CV 总权重 87（含共用的 X07）。
- 排序分 `rank_score = 0.5 * Score + 0.3 * Completeness * 100 + 0.2 * 科学价值 * 100`。科学价值由 X 射线通量（0.5）、光变振幅（0.3）、距离近邻度（0.2）加权，缺项不计入对应子权重。

**判决顺序**

1. 硬规则 S1–S4 命中即返回对应标签。
2. 无任何可评估类型规则 → `insufficient`。
3. 胜出类型（XRB 与 CV 得分高者）完整度 < 0.4 → `insufficient`（`obtain_missing_data`）。
4. 胜出类型得分 < 50 → `insufficient`（有缺失项为 `obtain_missing_data`，否则 `wait_for_more_data`）。
5. 两类得分差 < 15 → `ambiguous-type`。
6. 得分 ≥ 70 且完整度 ≥ 0.6 → `high_priority` / `follow_up_now`；得分 ≥ 50 且完整度 ≥ 0.6 → `candidate` / `wait_for_more_data`；其余 `evidence_limited` / `obtain_missing_data`。
7. 匹配为 `ambiguous` 时，`high_priority` 降为 `candidate`，动作改为 `wait_for_more_data`。

## 4. MCP 接口

工具名 `screen_ep_candidates`，只读。参数全部可选：

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `candidate_ids` | `list[str]`，最多 100 | 只筛选这些候选；省略时运行整个数据集 |
| `labels` | `list[str]` | 按标签筛选 |
| `minimum_score` | `float` | 只保留胜出得分不低于该值的候选 |
| `limit` | `int`，1–100 | 返回排名前 N 条 |

返回的 `result` 是 `ScreeningReport`：

- `dataset_id`、`rules_version`、`synthetic`、`total_candidates`、`returned`、`label_counts`、`warnings`；
- `rows`：`rank`、`candidate_id`、`name`、`label`、`tier`、`score`、`completeness`、`rank_score`、`key_evidence`（最多两条正证据，硬规则标注 `[+ hard rule]`）、`reverse_evidence`（最多一条负证据）、`missing_count`、`recommended_action`、`counterpart_ambiguous`、`matched_entry_id`。

完整档案存入结果存储，通过 `details.uri` 读取，内容为 `ScreeningResult`（`report` 加每源一份 `ScreeningDossier`：候选原文、`crossmatch`、全部匹配、`features`、`evidence`、`missing`、`verdict`、`limitations`）。内嵌表超过大小限制时 `result` 会置空，仅保留 `details.uri`。

## 5. 评测

`examples/evaluate_demo_c.py` 在 30 条合成案例上计算八项指标，并与“最近邻匹配 + SIMBAD/耀发/AGN 简单规则”的基线对比。结果在 `benchmarks/demo_c/evaluation_report.{json,md}`，任一指标未达目标时脚本以非零码退出。

| 指标 | 目标 | 当前 | 说明 |
| --- | --- | --- | --- |
| `label_accuracy` | 0.80 | 1.00 | 与专家标注标签一致的比例；基线 0.80，提升 20 个百分点 |
| `counterpart_accuracy` | 0.90 | 1.00 | `reliable_unique` 且 P_id ≥ 0.9 的案例中找对对应体的比例（19 条） |
| `insufficient_recall` | 0.90 | 1.00 | 标为 insufficient 的案例全部判为 insufficient |
| `traceability_rate` | 0.99 | 1.00 | 每份档案至少一条带特征值、阈值和出处的证据 |
| `provenance_rate` | 0.99 | 1.00 | 每条证据都有规则号、来源及检索时间或合成声明 |
| `pipeline_success_rate` | 0.95 | 1.00 | 端到端无异常的比例 |
| `max_latency_seconds` | 60 | 0.003 | 单条候选最大耗时（fixture，内存流水线） |
| `improvement_over_baseline_pp` | 10 | 20 | 标签准确率相对基线的提升 |

数据集构成：`demo-c-evaluation-v1` 版本 `1.1`（`synthetic: true`，WXT-only）。30 条案例全部使用 WXT 定位、`instrument: "WXT"`，不再含 `fxt_localization`。EP-DEMO-001–006 为 XRB-like（前三条类 LMXB、后三条类 HMXB），007–012 为 CV-like（前三条矮新星型、后三条磁 CV 型），均置于低密度天区（0.5–16 deg⁻²），对应体与告警中心相距 30–60″。013–015 AGN 负样本（013 置于 900 deg⁻² 以验证 S2 先于 S4），016–018 耀发负样本，019–020 GRB 负样本（期望 `insufficient`），021–026 边界样本（期望 `insufficient`；其中 021/022 为银面密集场触发 S4，023 为强消光、024 为多候选 ambiguous、025 为证据不足、026 为无对应体但有深度光学上限）。027/028 与 029/030 为两对定位半径鲁棒性样本（180″ 对 280″，密度 10 deg⁻²）。鲁棒性检查要求半径放大后标签不变、P_chance 不降、P_id 不升、得分不升。

这组满分是合成数据加上按案例设计的规则共同造成的，只说明实现与规则自洽、管线可跑通，**不能推断真实 EP 数据上的准确率**。

## 6. 复现方式

在仓库根目录、项目虚拟环境中执行：

```powershell
.venv/Scripts/python.exe examples/screen_demo_c.py -o out/demo_c_result.json
.venv/Scripts/python.exe examples/screen_demo_c.py --label CV-like --min-score 90 --limit 5 -o out/cv.json --dossiers out/cv_dossiers.json
.venv/Scripts/python.exe examples/evaluate_demo_c.py
.venv/Scripts/python.exe -m pytest tests/science/test_crossmatch.py tests/science/test_rule_engine.py tests/integration/test_screen_tool.py -q
```

`screen_demo_c.py` 支持 `--dataset` 指定自定义数据集 JSON，结构与 `demo_c_cases.json` 相同。

## 7. 局限与接入真实数据

1. **数据为合成 fixture。** 30 条案例的坐标、星等、光谱、光变均为人造，仅用于验证管线与规则语义。返回中始终带 `synthetic: true` 与警告。
2. **外部档案尚未接通。** 当前对应体作为一个整体从数据集读入，服务端没有实际查询 SIMBAD、Gaia、AllWISE、LAMOST、VSX、历史 X 射线与光学时域。接入点为实现 `ScreeningRepository`，把 `list_candidates` / `get_candidate` 换成由真实查询组装的候选；查询层需要新增超时、部分结果与缓存策略。
3. **FXT 观测信息不在本流程内。** 改版后 WXT 是唯一输入载荷；FXT 精定位、能谱与光变不再作为特征或匹配基线。后续如需联合分析，应作为独立的外部验证层，而不是重新并入 Demo C 的匹配过程。
4. **规则阈值是 v0.1 初值。** 如 C01 的 `ew > 1 Å`、C02 的 2 mag / 3–60 天、X02 的硬度 > 1 且持续 > 1 ks、X04 的 `ew_ha > 5 Å` 等由实现阶段确定，需要结合文献与专家意见校准；权重与 70/50/15 的档位阈值同样待复核。
5. **统计模型做了简化。** 局部密度为常数；星等先验用单一高斯；匹配误差按圆对称处理；未处理对应体自行、多历元位置变化与密集场混合效应；`P_chance` 采用泊松近似，近邻相关性未建模。
6. **WXT 定位口径尚未定稿。** 210″ 是项目工程约定，`confidence = 0.9` 只是合成数据的暂定标注。EP 数据中心的 WXT 源表 `pos_err` 中位约 2.6′（范围 1.8–3.6′，随显著性变化），与 GCN 告警的 3′（90% C.L. stat+sys）接近，但表内没有写明置信水平，因此真实记录一律以 `confidence: null` 入库，匹配与判决保持 `insufficient`，直到 EPSC 确认口径。误差分布、系统项与边缘效应均未进模型。
7. **M/L/T 矮星模板、LAMOST 误差与谱线混合、光学时域的采样偏差** 尚未进入特征，C02 的振幅与持续时间在真实巡天中存在信噪比截断。
8. **评测指标依赖专家标注。** 真实数据上的准确率、误报代价与阈值选择，需要用专家审定的真实样本集重做，当前 30 条只作冒烟与回归用途。

## 8. 版本

- `demo-c-v1`，规则 `0.1`，数据集 `1.1`（2026-12，修订）：`ScreeningLocalization.confidence` 允许为 `null`（未定）；未定时匹配层输出 `confidence_undetermined` 且不计算概率，判决层强制 `insufficient`。
- `demo-c-v1`，规则 `0.1`，数据集 `1.1`（2026-12）：改为 WXT-only，移除 FXT 定位优先逻辑，按 210″ WXT 半径重造合成评测集与鲁棒性样本；规则阈值未改。
- `demo-c-v1`，规则 `0.1`，数据集 `1.0`（2026-11）：首版实现，含合成评测集、八项指标与 MCP 工具接入。
