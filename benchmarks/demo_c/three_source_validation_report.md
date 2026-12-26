# Demo C 三源验证（AT 2019wey / X Per / EP240309a）

- 入口：MCP screen_ep_candidates (in-memory session, custom three-source repository)
- 规则版本：`0.2`；数据：`synthetic=false`
- 口径：`confidence=0.9`（已确认）；局地密度 `100 deg⁻²`（示意）
- 注意：confidence=0.90 为已确认口径（pos_err 角分、90% 包含半径）；局地源密度 100 deg⁻² 是示意值，不是实测值；三个源用于方向性验证，不构成准确率。

## 1. 三源结果总表

| 源 | 类型 | 表内行数 | as_reported 标签 | 硬规则 | 匹配判定 | blind 标签 |
| --- | --- | --- | --- | --- | --- | --- |
| AT 2019wey | XRB 正样本（LMXB，黑洞候选） | 19 | insufficient×19 | S4×14, none×5 | ambiguous×5, p_chance_too_high×14 | insufficient×19 |
| X Per | XRB 正样本（HMXB，Be/中子星持续脉冲星） | 19 | insufficient×19 | S4×19 | p_chance_too_high×19 | insufficient×19 |
| EP240309a | CV 正样本（中极激变变星） | 0（文献行 1 条） | insufficient×1 | S4 | p_chance_too_high | insufficient×1 |

## 2. 逐源详情与具体论文

### 2.1 AT 2019wey — XRB 正样本（LMXB，黑洞候选）

- 文献：
  - Yao et al. 2021, ApJ 920, 120；DOI: 10.3847/1538-4357/ac15f9；arXiv:2012.00169 — 多波段证认：银河系 LMXB，黑洞候选，硬态 Γ≈1.8
  - Yao et al. 2021, ApJ 920, 121；DOI: 10.3847/1538-4357/ac15f8；arXiv:2012.00160 — X 射线综合报告与能谱/时序
- 输入：19 行、19 个 obs、pos_err 1.979–2.432′、flux 1.64e-10–4.06e-10 erg/cm²/s、显著性 9.004–33.005、分类 XRB / LMXB。
- as_reported：标签 insufficient×19，硬规则 S4×14, none×5，匹配判定 ambiguous×5, p_chance_too_high×14。
- blind：标签 insufficient×19，匹配判定 no_counterpart×19。

### 2.2 X Per — XRB 正样本（HMXB，Be/中子星持续脉冲星）

- 文献：
  - La Palombara & Mereghetti 2007, A&A 474, 137；DOI: 10.1051/0004-6361:20077970；arXiv:0706.3972 — XMM-Newton：X 射线脉冲星，自转约 837-839 s
  - Reig 2011, Ap&SS 332, 1 — Be/X 射线双星综述：X Per 为持续型 Be/中子星 HMXB 原型
- 输入：19 行、19 个 obs、pos_err 2.323–3.037′、flux 1.66e-11–7.21e-11 erg/cm²/s、显著性 5.56–13.636、分类 XRB / HMXB。
- as_reported：标签 insufficient×19，硬规则 S4×19，匹配判定 p_chance_too_high×19。
- blind：标签 insufficient×19，匹配判定 no_counterpart×19。

### 2.3 EP240309a — CV 正样本（中极激变变星）

- 文献：
  - Ling et al. 2024, ATel #16546 — WXT 位置 (178.57,-50.29)、2.1′ 半径 90% C.L.（stat+sys）、触发时刻 2024-03-09T01:44:59 UTC、0.5-4 keV 通量 5-7e-12、FXT 位置 (178.566,-50.303) 约 10″
  - Xiao et al. 2025, A&A 701, A19；DOI: 10.1051/0004-6361/202554876；arXiv:2507.08304 — FXT 发现 231 s 脉动、kT>11 keV、d=309.5 pc、0.3-10 keV 光度约 2e32 erg/s
  - Potter et al. 2024, MNRAS 532, L21；arXiv:2405.01996 — 光学光谱/测光证认为 intermediate polar（CV）：轨道 3.7614 h、白矮星自转 238.2 s
- 输入（文献构造，非源表）：RA 178.57°, Dec -50.29°, pos_err 2.1′（radius, 90% C.L. statistical and systematic (ATel 16546)），触发 2024-03-09T01:44:59Z (ATel 16546)，flux 6.0e-12 erg/cm²/s（0.5-4 keV range 5e-12 to 7e-12 erg/cm2/s; midpoint used），显著性 None。
- 对应体：RA 178.566°, Dec -50.303°（FXT position and optical class, ATel 16546 + Potter et al. 2024），与 WXT 位置夹角 47.7″，分类 Intermediate polar (CV)，期望 known-CV。
- as_reported：判决 insufficient，tier=insufficient，硬规则 S4，匹配判定 p_chance_too_high（p_chance=0.5286，sigma_ep=58.7″，匹配半径=176.1″）。
- blind：判决 insufficient，硬规则 S4，匹配判定 no_counterpart。


## 3. 结论

- AT 2019wey：19 行；as_reported 标签 insufficient×19（硬规则 S4×14, none×5，匹配判定 ambiguous×5, p_chance_too_high×14，其中 reliable_unique 0 行）；blind 标签 insufficient×19（匹配判定 no_counterpart×19）。
- X Per：19 行；as_reported 标签 insufficient×19（硬规则 S4×19，匹配判定 p_chance_too_high×19，其中 reliable_unique 0 行）；blind 标签 insufficient×19（匹配判定 no_counterpart×19）。
- EP240309a：文献行 1 条；as_reported 判决 insufficient（tier=insufficient，硬规则 S4，匹配判定 p_chance_too_high，p_chance=0.5286，sigma_ep=58.7″，匹配半径=176.1″）；blind 判决 insufficient（硬规则 S4，匹配判定 no_counterpart）。
- 三源均为已知源，但规则 0.2 要求 S1-S3 仅在匹配判定为 reliable_unique 时触发：在 confidence=0.90、密度 100 deg⁻²（示意）下，三源 39 条 as_reported 候选没有一条达到 reliable_unique（X Per 19/19、EP240309a 1/1 为 p_chance_too_high，AT 2019wey 14/19 为 p_chance_too_high、5/19 为 ambiguous），因此 as_reported 也全部判 insufficient，不再给出 known-* 标签；blind 视图同样全部 insufficient。
- 与收紧前（规则 0.1）的差异：当时 S1 只读 F11 分类、不检查匹配质量，三源均得到 known-XRB / known-CV；现在标签受匹配质量约束，代价是在示意密度下已知源也拿不到已知标签。真实密度与更准确的对应体位置一旦确认，reliable_unique 才会出现。

## 4. 限制

- AT 2019wey 与 X Per 的 19+19 行来自本地 2026-11-16 至 11-18 WXT 源表；表内期望标签取自 category/classification，与 as_reported 的参考对应体同源，不是独立真值，只能说明链路自洽。
- EP240309a 不在本地源表，其输入由文献数值手工构造（ATel 16546、Xiao et al. 2025、Potter et al. 2024）；对应体坐标取 FXT 位置，分类为文献已证认，不是 2024-03 当时 的 WXT 原始数据库记录。
- EP240309a 的 WXT 显著性与通量误差未在文献中给出，保持为空；flux 取 ATel 所报 5e-12–7e-12 范围的中点 6e-12。
- 局地源密度 100 deg⁻² 为示意值，影响匹配层 p_chance 判定（EP240309a 对应体偏移约 48″，在该密度下落入 p_chance_too_high）；规则 0.2 要求 S1-S3 仅在匹配判定为 reliable_unique 时触发，因此三源在 as_reported 视图下也判 insufficient；若按实测密度或更准确的对应体位置得到 reliable_unique，则恢复 S1 的 known-* 标签。
- confidence=0.90 与 k_match=3.0 的组合下，p_chance 与匹配半径都是示意密度下的演示结果，不是真实准确率。
