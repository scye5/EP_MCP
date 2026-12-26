# Demo C 真实源验证：做法、XRB 判据、MCP 接入与 3 个测试源

日期：2026-12-19。用途：说明 Demo C 的实现路径、X 射线双星的验证判据、MCP 接入方式，并给出 3 个有文献定论的测试源及当前 EP 数据对照。

## 1. Demo C 怎么做

四段流水线，仓库已有实现，MCP 工具为 `screen_ep_candidates`。

1. **取数**：输入一条 EP/WXT 暂现源（位置、误差半径 `pos_err`、通量、显著性、时间），并检索误差圆内的对应体（SIMBAD/NED、Gaia、AllWISE、LAMOST、VSX、高能历史、光学时域）。
2. **贝叶斯匹配**（`services/crossmatch.py`）：由定位半径与包含概率换算 σ，合成 σ_EP 与系统项，在 `k_match = 3` 倍匹配半径内计算偶然对齐概率 `P_chance`、似然比 `LR`、后验概率 `P_id`，输出 `reliable_unique` / `ambiguous` / `no_counterpart` / `p_chance_too_high` / `confidence_undetermined`。
3. **特征提取**（`services/screening_evidence.py`）：F00–F12，覆盖匹配摘要、X 射线通量与硬度、光变/持续时标、Gaia 视差与银盘位置、WISE 中红外颜色、光谱发射线（LAMOST）、历史通量比、已知分类与 M 矮星耀发。
4. **规则判决**（`services/rule_engine.py` + 数据 `demo_c_rules.yaml`）：先走硬规则 S1 已知源（→ `known-XRB` / `known-CV`）、S2 AGN、S3 恒星耀发、S4 信息不足，再走 16 条带权计分规则；规则 0.2 起 S1–S3 仅在匹配判定为 `reliable_unique` 时触发，非 `reliable_unique` 一律判 `insufficient`；缺失特征不计入分母，输出分数、完整度、证据链、缺失项、档位与建议动作。

当前状态：链路、30 条合成评测集（规则 0.2 下标签 28/30 一致即 93.33%，8 项指标全 PASS）与 MCP 工具已通；真实 WXT 源表 CSV 已找回并接入 `examples/demo_c_real_comparison.py`（CSV 不入库），在 `confidence=null` 下跑完 1006 条 `type=source` 的“按源表原样 / 盲筛”两口径对照，结果见 `benchmarks/demo_c/real_comparison_report.{md,json}`。`pos_err` 的包含概率已于 2026-12-23 确认为 0.90（单位为角分）；规则 0.2 要求匹配判定 `reliable_unique` 才给标签，但真实参考对应体缺 Gaia 星等、无法计算 P_id，按 0.90 补值补密度后仍无一行 `reliable_unique`，因此原样与盲筛均全 `insufficient`（见第 8 节）。剩余阻塞是实测局地源密度、真实对应体星等与硬度/光变/光谱等特征。

## 2. 怎么验证 X 射线双星

XRB 没有单一条目可以“一票确认”，需要多波段证据链收敛；Demo C 的 `XRB-like` 只是“值得后随的候选”，不是终态分类。判据按权重排列：

1. **位置与时标关联**：光学/红外对应体落在 WXT 误差圆内（几角秒到 2–3′）；X 射线触发与光学/历史活动在时间上对应。
2. **X 射线性质**：通量、硬度比（软/硬）、能谱状态（BH-LMXB 硬态幂律 Γ≈1.7–2；NS 系统可有热辐射/脉冲）、时变（闪烁、QPO、爆发持续时标）、是否出现过 Type I X 射线暴或脉冲。
3. **光学/红外对应体与距离**：Gaia 视差给距离，换算 L_X（0.5–10 keV）；XRB 的 L_X 典型 10^32–10^38 erg/s，CV/耀发星低得多；AllWISE 颜色排除 AGN（W1−W2 > 0.8 点源楔形）。
4. **光谱**：LAMOST/光学光谱；LMXB 有吸积盘发射线（Hα、He II 等），HMXB 有 Be 星发射线或早型星特征，CV 有 He II/He I 发射线与强时变；M 矮星耀发有 Hα 与色球活动；AGN 有窄线/红移。
5. **排除项**：AGN（WISE 楔形、亮宿主、窄线）、恒星耀发（短时标、M 矮星、无吸积证据）、GRB 余辉（快速衰减、无对应体）。
6. **文献/历史证据**：SIMBAD/VSX 分类、MAXI/Swift/ROSAT 历史探测、GCN/ATel、射电与红外后随。

输出口径：匹配判定为 `reliable_unique` 且已有定论的对应体属已知 XRB/CV → `known-XRB`/`known-CV`；无已知分类但证据指向 → `XRB-like`/`CV-like`；两类证据接近 → `ambiguous-type`；匹配不可靠、关键特征缺失或被误判为不完整场 → `insufficient`。

## 3. 怎么搭上 MCP

已搭好，接的是官方 `mcp` SDK 的 stdio 服务，加工具只需四个落点：

- `models/screening.py`：输入/输出数据模型（`ScreeningCandidate`、`ScreeningReport`、`ScreeningResult` 等）。
- `tools/schemas.py`：`ScreenInput`，字段 `candidate_ids`、`labels`、`minimum_score`、`limit`。
- `tools/operations.py`：`Operations.screen_candidates`，调用 `ScreeningService.screen()` 并封装为 `Payload`（`details` 存 `ScreeningResult`）。
- `tools/registration.py` + `server.py`：注册 `Tool("screen_ep_candidates", ...)`；`server.py` 装配 `ScreeningService(FixtureScreeningRepository.bundled())`。

Agent 侧调用示例（MCP JSON 参数）：

```json
{"candidate_ids": ["EP-DEMO-001"], "labels": ["XRB-like"], "minimum_score": 50, "limit": 10}
```

返回 `structuredContent`：`status`、`synthetic`、`rows`（rank、candidate_id、label、tier、score、completeness、rank_score、key_evidence、reverse_evidence、missing_count、recommended_action、matched_entry_id）、`label_counts`、`warnings`、`details.uri`（存完整 `ScreeningResult`，含每个源的 F00–F12 特征、匹配详情、缺失项、判决理由）。

真实数据接入只换仓库：实现 `ScreeningRepository`（`list_candidates` / `get_candidate` / `evaluation_cases`），在 `server.py` 替换 `FixtureScreeningRepository`，输入输出协议与工具名都不变。

## 4. 三个可验证的测试源

### 4.1 AT 2019wey（LMXB，黑洞候选）——XRB 正样本

- **文献判决**：银河系低质量 X 射线双星（LMXB），吸积体为黑洞或中子星，黑洞选项占优；硬态幂律 Γ≈1.8，通量约 1 mCrab 上升到约 20 mCrab；伴星为 P≲16 h、<1 M☉ 的短周期低质量星。
  - Yao et al. 2021, ApJ 920, 120（多波段，`arXiv:2012.00169`，DOI 10.3847/1538-4357/ac15f9）
  - Yao et al. 2021, ApJ 920, 121（X 射线综合报告，`arXiv:2012.00160`，DOI 10.3847/1538-4357/ac15f8）
- **当前 EP 数据（WXT 源表，2026-11-16 至 11-18）**：19 条检测、19 个 `obs_id`；中心约 RA 68.835°, Dec +55.381°（与 SRGA J043520.9+552226 位置在 1′ 内）；`pos_err` 1.98–2.43′；`flux` 1.64×10⁻¹⁰–4.06×10⁻¹⁰ erg/cm²/s；`significance` 9–33；`in_outburst` 全为 False；`tags` 全为 `known_source`；`category/classification` 全为 XRB/LMXB；`ai_prob`≈1。
- **对照判断**：位置与 SIMBAD 对照体一致；分类、显著性、通量与 LMXB 相容；`known_source` 表示上游已识别的已知源，不是新发现。
- **Demo C 预期判决**：若对应体 SIMBAD 类型 LMXB 且匹配判定为 `reliable_unique` → `known_class=XRB`，走 S1 为 `known-XRB`。按已确认的 `confidence=0.90` 与示意密度 100 deg⁻² 重算，19 行匹配判定为 `p_chance_too_high×14、ambiguous×5`，没有 `reliable_unique`，规则 0.2 下原样口径全部判 `insufficient`（规则 0.1 时曾给 `known-XRB`）；盲筛 19 行同样 `insufficient`。若故意去掉已知标签当作盲源，仅凭这 19 行的位置/通量/显著性会缺硬度、光变与光谱，应判 `insufficient`（诚实拒判），补齐 F02/F03/F10 与光学/光谱后才应上升为 `XRB-like`。

### 4.2 X Persei / X Per（HMXB，Be/中子星持续脉冲星）——XRB 正样本

- **文献判决**：持续型 Be/中子星大质量 X 射线双星（HMXB），X 射线脉冲星自转约 837–839 s，轨道约 250 d，L_X≈10³⁵ erg/s，是该子类的原型。
  - La Palombara & Mereghetti 2007, A&A 474, 137（XMM-Newton，DOI 10.1051/0004-6361:20077970，`arXiv:0706.3972`）
  - Reig 2011, Ap&SS 332, 1（Be/X-ray binaries 综述）
- **当前 EP 数据**：19 条检测、19 个 `obs_id`；RA 58.837°, Dec +31.037°；`pos_err` 2.32–3.04′；`flux` 1.66×10⁻¹¹–7.21×10⁻¹¹ erg/cm²/s；`significance` 5.6–13.6；19 条中 `in_outburst` True 仅 1 条；`tags` 全为 `known_source`；`category/classification` XRB/HMXB。
- **对照判断**：位置与 X Persei 光学星一致；通量低于 Cyg X-1/Cyg X-2 等亮源，符合 Be/X 持续低亮度特征；大部分不在 outburst，与持续型而非暂现型爆发一致。
- **Demo C 预期判决**：匹配判定 `reliable_unique` 时 S1 → `known-XRB`；盲筛因缺硬度/光谱/光变数值 → `insufficient`。当前 `confidence=null` 与按 0.90/示意密度 100 deg⁻² 补值两种口径下，19 行匹配判定分别为 `confidence_undetermined` 与 `p_chance_too_high`，规则 0.2 下均为 `insufficient`。

### 4.3 EP240309a / EP J115415.8−501810（CV，中极激变变星）——CV 正样本

- **文献判决**：EP/WXT 在调试期探测到的 X 射线暂现源，光学与 FXT 后随确认为激变变星中的中极（intermediate polar）：白矮星自转 238.2 s（光学）/231 s（FXT 0.3–2 keV），轨道约 3.76 h，Gaia 视差距离 309.5 pc，0.3–10 keV 光度约 2×10³² erg/s。
  - Xiao et al. 2025, A&A 701, A19（`arXiv:2507.08304`）
  - Potter et al. 2024, MNRAS 532, L21（`arXiv:2405.01996`，光学光谱与测光分类）
- **当前 EP 数据**：不在本地 2026-11-16 至 11-18 的 WXT 源表内（事件为 2024-03-09）；目前可用的是论文中的 WXT 发现位置、FXT 能谱/脉动结果与光学证认，原始 WXT 事件文件仍处保护期，需通过 EP 归档权限申请。
- **对照判断**：WXT 位置（EP J115415.8−501810）与光学后随一致；FXT 与光学周期相互印证；光度 10³² erg/s 落在 CV 范围。
- **Demo C 预期判决**：若对应体 SIMBAD/VSX 分类为中极/激变变星且匹配判定为 `reliable_unique` → S1 → `known-CV`；在 `confidence=0.90`、示意密度 100 deg⁻² 下对应体偏移 47.7″ 落入 `p_chance_too_high`，规则 0.2 下判 `insufficient`；盲筛需 He II/He I 发射线、快速光变、短周期等证据，当前数据下同样 `insufficient`。

### 4.4 备用源

- **Cyg X-1**（HMXB，黑洞；Miller-Jones et al. 2021, Science 371, 1046）、**Cyg X-2**（NS LMXB，Z 源；Hasinger & van der Klis 1989, A&A 225, 79）在本地表中有 4 条、5 条检测，通量 1–4×10⁻⁹ erg/cm²/s、显著性 60–120，可作为高信噪比的已知 XRB 回归样例（规则 0.2 下仍须匹配判定 `reliable_unique` 才给 `known-XRB`）。

## 5. 现在 EP 能拿到的数据与对照方法

- **本地 WXT 源表**（`wxt_so_2026-11-16_2026-11-19(1).csv`）：1236 行、45 列、60 个 `obs_id`，含 1006 条 `type=source`，其中 XRB 140 条、CV 14 条；字段有 `ra/dec`、`pos_err`（角分）、`flux`、`significance`、`r_ra/r_dec/r_sep`（参考对应体）、`category/classification`、`ai_*`、`in_outburst`、`tags` 等；**没有**硬度比、数值光变、能谱数值、`pos_err` 的包含概率。
- **EP 公开入口**：GCN Circulars / ATel 与 EP 告警（仓库工具 `search_ep_alerts`、`get_ep_alerts`、`search_gcn_context`）；EP 公开归档与 EPSA 的 FXT Level 1–3 产品（`search_fxt_observations`、`check_ep_coverage`、`get_ep_data_inventory` 等）；WXT 事件数据按项目规定有保护期。
- **对照判据**：① 位置：EP 位置与文献/光学位置之差应在 `pos_err` 内；② 通量与显著性：数量级、变化趋势与文献所述状态相容（如 AT 2019wey 的 LMXB 量级、X Per 的低持续通量）；③ 分类：CSV 的 `category/classification` 与文献定论一致；④ 标签：`known_source` 与文献已知源一致；⑤ Demo C：有已知分类且匹配判定 `reliable_unique` 时 S1 给 `known-XRB/known-CV`，无已知分类或匹配不可靠则只能因证据不足给 `insufficient`，不应凭空给正标签。

## 6. 怎么判断“是不是真的”——执行顺序

1. 先用 4.1–4.3 做人工对照（已完成上述核对）：文献判决 vs CSV 标签/位置/通量/显著性。
2. 再把源表导入真实 `ScreeningRepository`：已实现外部脚本导入与两口径对照（`examples/demo_c_real_comparison.py`，结果 `benchmarks/demo_c/real_comparison_report.{md,json}` 与逐行 `real_comparison_rows.csv`）。按源表原样入库时 187 条 `stellar_flare` 经 S3 判 `excluded-flare`，其余 819 条（含 140 条 XRB、14 条 CV、222 条 AGN）均为 `insufficient`；盲筛 1006 条全部 `insufficient`，类型假阳性 0。原因：`confidence=null` 时匹配层直接跳过，拿不到主对应体，F11 缺省，S1/S2 无法命中。
3. 补上 AllWISE/LAMOST/VSX/光学时域/高能历史后，对 AT 2019wey、X Per 等检查是否从 `insufficient` 上升为 `XRB-like`，并核对 F02/F03/F10 证据是否来自真实测量而非默认值。
4. `pos_err` 的置信水平与单位已于 2026-12-23 确认（90%，角分）；已按 `confidence=0.90` 重跑补值对照（第 8 节）。局地密度仍缺实测值；独立真值混乱矩阵待真值表后按预注册协议产出。

## 7. 风险与边界

- 3 个源只够做冒烟与方向验证，不构成统计评测；真实评测至少要用表内 140 条 XRB、14 条 CV 加人工审定的盲源集。
- 当前源表 `tags=known_source` 会让 S1 直接命中，容易把“查表”当成“筛选能力”；必须做去标签的盲筛对照。
- 没有硬度、光变、能谱数值时，盲筛只能 `insufficient`；把这种输入硬调到 `XRB-like` 就是伪造精度。
- EP240309a 的原始 WXT/FXT 数据权限与可复现性需单独确认；论文数值只能作参考判决，不能直接当评测行入库。

## 8. 补值对照结果（2026-12-24，规则 0.2 匹配质量门槛）

EP 侧已确认 `pos_err` 单位为角分、为 90% 包含半径，因此 `confidence=0.90` 是真实口径，不再是假设值；局地源密度仍无实测值，脚本保留示意值 `100 deg⁻²` 仅用于展示匹配层行为。`examples/demo_c_filled_comparison.py`（参数 `--confidence`、`--density-per-deg2`，默认 0.90 / 100）经 MCP `screen_ep_candidates` 重跑真实表，结果写入 `benchmarks/demo_c/filled_comparison_report.{md,json}` 与 `filled_comparison_rows.csv`。**密度是示意值，本报告不是准确率。**

| 视图 | 原样（confidence=null） | 补值（confidence=0.90，密度=100 deg⁻²） |
| --- | --- | --- |
| as_reported | insufficient×1006；匹配判定 confidence_undetermined×1006；硬规则 none×1006；期望命中 0/563 | insufficient×1006；匹配判定 ambiguous×90、no_counterpart×64、p_chance_too_high×852；硬规则 S4×914、none×92；期望命中 0/563 |
| blind | insufficient×1006；confidence_undetermined×1006 | insufficient×1006；匹配判定 no_counterpart×1006；硬规则 S4×914、none×92 |

- 规则 0.2 要求 S1–S3 仅在匹配判定为 `reliable_unique` 时触发、非 `reliable_unique` 不进入计分。补值后 as_reported 的 942 条 `p_chance_too_high`/`ambiguous` 与 64 条 `no_counterpart` 全部被拒判，带非 `insufficient` 标签的行为 0（规则 0.1 时为 552 行）。
- 补值后没有任何一行达到 `reliable_unique`：源表的参考对应体只有位置与分类、缺 Gaia 星等，`LR` 与 `P_id` 无法计算（`P_id` 为空时只能落入 `ambiguous`/`p_chance_too_high`）。因此在示意密度下，连参考对应体的已知分类也无法经 S1/S2/S3 转成标签；期望命中从规则 0.1 的 559/563 降为 0/563。这不是解析或实现退化，而是“匹配不可靠就不贴标签”的直接结果。
- 密度敏感性（`containment_assumption_report`）：confidence=0.90 固定、密度 10/100/1000 deg⁻² 时，标签分布均为 `insufficient×1006`（唯一一种分布）；匹配判定仍从 `ambiguous×942` 转为 `p_chance_too_high×942`。规则 0.1 时标签不随密度变是因为硬规则不看匹配质量；规则 0.2 下是因为没有可靠匹配，两个版本的原因不同。
- 盲筛补值后仍全 `insufficient`：源表无硬度、光变与光谱，盲筛缺少 XRB-like/CV-like 计分特征，且全部 `no_counterpart`。
- 换密度重跑：`python examples\demo_c_filled_comparison.py --csv <csv> --density-per-deg2 10`（`--confidence` 默认 0.900）。

## 9. 三源验证（2026-12-24，规则 0.2）

`examples/demo_c_three_source_validation.py` 经真实 MCP `screen_ep_candidates` 对 4.1–4.3 三个源跑原样/盲筛两视图（`confidence=0.90`；密度 100 deg⁻² 仍为示意），产物为 `benchmarks/demo_c/three_source_validation_report.{json,md}`。

| 源 | 表内行数 | as_reported 标签 / 硬规则 / 匹配判定 | blind 标签 |
| --- | --- | --- | --- |
| AT 2019wey | 19 | insufficient×19；S4×14、none×5；ambiguous×5、p_chance_too_high×14 | insufficient×19 |
| X Per | 19 | insufficient×19；S4×19；p_chance_too_high×19 | insufficient×19 |
| EP240309a | 0（文献行 1） | insufficient×1；S4；p_chance_too_high（p_chance=0.529，σ=58.7″，半径=176.1″） | insufficient×1（S4，no_counterpart） |

- AT 2019wey 与 X Per 的 19+19 行取自本地源表；文献为 Yao et al. 2021, ApJ 920, 120/121（DOI 10.3847/1538-4357/ac15f9、ac15f8）与 La Palombara & Mereghetti 2007, A&A 474, 137（DOI 10.1051/0004-6361:20077970）、Reig 2011, Ap&SS 332, 1。
- EP240309a 不在本地源表，其单条输入由文献数值构造：Ling et al. 2024, ATel #16546（WXT 位置 178.57°, −50.29°；2.1′ 半径 90% C.L.，stat+sys；触发 2024-03-09T01:44:59 UTC；0.5–4 keV 通量 5–7×10⁻¹² erg/cm²/s，取中点 6×10⁻¹²）；对应体坐标取 FXT 位置 (178.566°, −50.303°，约 10″)，与 WXT 位置夹角 47.7″；分类 Intermediate polar（CV）依 Potter et al. 2024, MNRAS 532, L21（arXiv:2405.01996）与 Xiao et al. 2025, A&A 701, A19（DOI 10.1051/0004-6361/202554876）。WXT 显著性与通量误差文献未给，留空。表内行来自源表，仍非独立真值。
- 三源均为已知源，但 39 条 as_reported 中 0 条达到 `reliable_unique`（X Per 19/19、EP240309a 1/1 为 `p_chance_too_high`；AT 2019wey 14/19 `p_chance_too_high`、5/19 `ambiguous`），规则 0.2 下 as_reported 与 blind 均全 `insufficient`，不再出现 `known-*`；规则 0.1 时三源曾凭 S1 得到 `known-XRB`/`known-CV`。真实密度与更准确的对应体位置确认后才可能恢复。

## 10. 类别与定位残差审计（2026-12-26，规则 0.2）

`examples/demo_c_gap_audit.py` 结合真实源表与补值对照逐行明细，输出 `benchmarks/demo_c/gap_audit_report.{md,json}` 与 `gap_audit_rows.csv`。

| 类别 | 行数 | 期望标签 | 匹配判定 | 期望命中 |
| --- | --- | --- | --- | --- |
| XRB | 140 | known-XRB×140 | ambiguous×31、no_counterpart×1、p_chance_too_high×108 | 0/140 |
| CV | 14 | known-CV×14 | no_counterpart×1、p_chance_too_high×13 | 0/14 |
| Star | 344 | excluded-flare×187、其余无类型期望 | no_counterpart×8、p_chance_too_high×336 | 0/187 |
| AGN | 222 | excluded-AGN×222 | ambiguous×1、no_counterpart×2、p_chance_too_high×219 | 0/222 |

- XRB 与 CV 两类 154 行的 `reliable_unique` 均为 0，因此 S1 不触发，known-XRB / known-CV 为 0；这与三源验证一致，根因是参考对应体缺 Gaia 星等且密度为示意值。
- 947 条有参考对应体的行：θ 中位 56.4″、90% 分位 126.1″、最大 209.0″；q = θ/pos_err 中位 0.368、90% 分位 0.765、95% 分位 0.924，96.5% 在 `1×pos_err` 内、100% 在 `2×pos_err` 内。按 `pos_err` 为 90% 包含半径（σ_ep = pos_err/2.146）的口径，q90 < 1 表示 `pos_err` 偏保守，无需额外系统项。因参考对应体与 WXT 位置同源于 EP 管线且 `r_sep` 有上限（≤约 210″），该诊断仅作内部一致性参考，不作为独立误差标定。
- 分层：pos_err 四分位 Q1–Q4 的 q90 依次为 0.638、0.718、0.777、0.833；|b|<15° 与 |b|≥15° 的 q90 为 0.734、0.775，未见明显银纬依赖。
- Gaia EDR3 单点实测（2026-12-26，(350.858°, +58.811°)，半径 0.282°，`G ≤ 21`）：10555 源 ≈ 42248 deg⁻²，约为示意密度 100 deg⁻² 的 422 倍。这提示真实银河面视场中，以 1.8–3.6′ WXT 误差单独定位光学对应体的机会概率很高，规则 0.2 的真实表 `insufficient` 是物理上合理的保守拒判，而不是工程退化。
