# Demo C 对照结果

- 数据：`demo-c-evaluation-v1`（synthetic=True），规则版本 `0.2`
- 入口：MCP screen_ep_candidates (fixture mode, in-memory session)
- 标签一致：28/30；对应体一致：27/28（仅统计有期望对应体的案例）

## 1. 30 条逐条对照

| rank | id | 类别 | 预期标签 | 实际标签 | 一致 | 预期对应体 | 匹配对应体 | 匹配判定 | P_chance | P_id | 得分 | 档位 | 动作 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | EP-DEMO-001 | known_xrb | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.254 | 0.938 | 72.6 | high_priority | follow_up_now |
| 9 | EP-DEMO-002 | known_xrb | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.222 | 0.957 | 72.6 | high_priority | follow_up_now |
| 11 | EP-DEMO-003 | known_xrb | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.284 | 0.940 | 72.6 | high_priority | follow_up_now |
| 14 | EP-DEMO-004 | known_xrb | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.154 | 0.932 | 67.2 | candidate | wait_for_more_data |
| 16 | EP-DEMO-005 | known_xrb | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.189 | 0.932 | 67.2 | candidate | wait_for_more_data |
| 15 | EP-DEMO-006 | known_xrb | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.269 | 0.905 | 67.2 | candidate | wait_for_more_data |
| 1 | EP-DEMO-007 | known_cv | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.222 | 0.952 | 100.0 | high_priority | follow_up_now |
| 2 | EP-DEMO-008 | known_cv | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.269 | 0.946 | 100.0 | high_priority | follow_up_now |
| 3 | EP-DEMO-009 | known_cv | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.189 | 0.956 | 100.0 | high_priority | follow_up_now |
| 7 | EP-DEMO-010 | known_cv | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.154 | 0.971 | 100.0 | high_priority | follow_up_now |
| 8 | EP-DEMO-011 | known_cv | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.254 | 0.953 | 100.0 | high_priority | follow_up_now |
| 4 | EP-DEMO-012 | known_cv | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.205 | 0.958 | 100.0 | high_priority | follow_up_now |
| 20 | EP-DEMO-013 | negative_agn | excluded-AGN | insufficient | 否 | c1 | c1 | p_chance_too_high | 1.000 | 0.126 | - | insufficient | obtain_missing_data |
| 21 | EP-DEMO-014 | negative_agn | excluded-AGN | excluded-AGN | 是 | c1 | c1 | reliable_unique | 0.136 | 0.964 | - | excluded | exclude |
| 22 | EP-DEMO-015 | negative_agn | excluded-AGN | excluded-AGN | 是 | c1 | c1 | reliable_unique | 0.099 | 0.954 | - | excluded | exclude |
| 23 | EP-DEMO-016 | negative_flare | excluded-flare | insufficient | 否 | c1 | c1 | ambiguous | 0.171 | 0.891 | - | insufficient | obtain_missing_data |
| 24 | EP-DEMO-017 | negative_flare | excluded-flare | excluded-flare | 是 | c1 | c1 | reliable_unique | 0.171 | 0.923 | - | excluded | exclude |
| 25 | EP-DEMO-018 | negative_flare | excluded-flare | excluded-flare | 是 | c1 | c1 | reliable_unique | 0.171 | 0.937 | - | excluded | exclude |
| 26 | EP-DEMO-019 | negative_grb | insufficient | insufficient | 是 | c1 | - | no_counterpart | 1.000 | - | - | insufficient | obtain_missing_data |
| 19 | EP-DEMO-020 | negative_grb | insufficient | insufficient | 是 | c1 | c1 | reliable_unique | 0.099 | 0.960 | -23.1 | insufficient | obtain_missing_data |
| 27 | EP-DEMO-021 | boundary | insufficient | insufficient | 是 | c1 | c1 | p_chance_too_high | 1.000 | 0.001 | - | insufficient | obtain_missing_data |
| 28 | EP-DEMO-022 | boundary | insufficient | insufficient | 是 | c1 | c1 | p_chance_too_high | 1.000 | 0.007 | - | insufficient | obtain_missing_data |
| 18 | EP-DEMO-023 | boundary | insufficient | insufficient | 是 | c1 | c1 | reliable_unique | 0.080 | 0.986 | -25.0 | insufficient | obtain_missing_data |
| 29 | EP-DEMO-024 | boundary | insufficient | insufficient | 是 | - | c1 | ambiguous | 0.061 | 0.492 | - | insufficient | obtain_missing_data |
| 17 | EP-DEMO-025 | boundary | insufficient | insufficient | 是 | c1 | c1 | reliable_unique | 0.061 | 0.990 | 20.0 | insufficient | obtain_missing_data |
| 30 | EP-DEMO-026 | boundary | insufficient | insufficient | 是 | - | - | no_counterpart | 0.010 | - | - | insufficient | obtain_missing_data |
| 12 | EP-DEMO-027 | robustness | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.142 | 0.958 | 72.6 | high_priority | follow_up_now |
| 13 | EP-DEMO-028 | robustness | XRB-like | XRB-like | 是 | c1 | c1 | reliable_unique | 0.310 | 0.910 | 72.6 | high_priority | follow_up_now |
| 5 | EP-DEMO-029 | robustness | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.142 | 0.970 | 100.0 | high_priority | follow_up_now |
| 6 | EP-DEMO-030 | robustness | CV-like | CV-like | 是 | c1 | c1 | reliable_unique | 0.310 | 0.935 | 100.0 | high_priority | follow_up_now |

## 2. 按类别汇总

| 类别 | 案例数 | 预期标签分布 | 实际标签分布 | 一致 |
| --- | --- | --- | --- | --- |
| known_xrb | 6 | XRB-like×6 | XRB-like×6 | 6/6 |
| known_cv | 6 | CV-like×6 | CV-like×6 | 6/6 |
| negative_agn | 3 | excluded-AGN×3 | excluded-AGN×2, insufficient×1 | 2/3 |
| negative_flare | 3 | excluded-flare×3 | excluded-flare×2, insufficient×1 | 2/3 |
| negative_grb | 2 | insufficient×2 | insufficient×2 | 2/2 |
| boundary | 6 | insufficient×6 | insufficient×6 | 6/6 |
| robustness | 4 | CV-like×2, XRB-like×2 | CV-like×2, XRB-like×2 | 4/4 |

## 3. 排序前 5（rank_score）

| rank | id | 标签 | 档位 | 得分 | rank_score |
| --- | --- | --- | --- | --- | --- |
| 1 | EP-DEMO-007 | CV-like | high_priority | 100.0 | 84.82 |
| 2 | EP-DEMO-008 | CV-like | high_priority | 100.0 | 84.72 |
| 3 | EP-DEMO-009 | CV-like | high_priority | 100.0 | 84.61 |
| 4 | EP-DEMO-012 | CV-like | high_priority | 100.0 | 84.42 |
| 5 | EP-DEMO-029 | CV-like | high_priority | 100.0 | 84.31 |

## 4. 定位半径鲁棒性对

| 组 | 案例 | 标签 | P_chance | P_id | 得分 | 标签稳定 | P_chance 不降 | P_id 不升 | 得分不升 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| xrb_radius | EP-DEMO-027, EP-DEMO-028 | XRB-like, XRB-like | 0.142 → 0.310 | 0.958 → 0.910 | 72.6 → 72.6 | 是 | 是 | 是 | 是 |
| cv_radius | EP-DEMO-029, EP-DEMO-030 | CV-like, CV-like | 0.142 → 0.310 | 0.970 → 0.935 | 100.0 → 100.0 | 是 | 是 | 是 | 是 |

## 5. 三个真实测试源对照（文献判决 vs 本地 WXT 表 vs Demo C 口径）

> 本节来自 `docs/demo_c-real-validation-cn.md` 的文档级核对；真实 WXT 源表的逐条重算见 `real_comparison_report.md`（`examples/demo_c_real_comparison.py` 生成），其 `confidence` 仍为未定。

| 源 | 类型 | 文献判决 | 本地 WXT 表数据 | Demo C 口径 |
| --- | --- | --- | --- | --- |
| AT 2019wey | XRB 正样本（LMXB，黑洞候选） | Yao et al. 2021, ApJ 920, 120/121：银河系 LMXB，硬态 Γ≈1.8，伴星 P≲16 h、<1 M☉ | 本地 WXT 源表 19 条检测（19 个 obs_id）；pos_err 1.98–2.43′；flux 1.64e-10–4.06e-10 erg/cm²/s；significance 9–33；tags=known_source；category/classification=XRB/LMXB | 规则 0.2 下须匹配判定 reliable_unique 才触发 S1 known-XRB；示意密度 100 deg⁻² 时 19 行均为 p_chance_too_high 或 ambiguous → insufficient；盲筛缺硬度/光变/光谱 → insufficient；confidence=null → insufficient |
| X Persei / X Per | XRB 正样本（HMXB，Be/中子星持续脉冲星） | La Palombara & Mereghetti 2007, A&A 474, 137；Reig 2011, Ap&SS 332, 1：Be/X 双星，脉冲周期约 837–839 s，轨道约 250 d，L_X≈10^35 erg/s | 本地 WXT 源表 19 条检测（19 个 obs_id）；pos_err 2.32–3.04′；flux 1.66e-11–7.21e-11 erg/cm²/s；significance 5.6–13.6；in_outburst 仅 1/19 为 True；tags=known_source；category/classification=XRB/HMXB | 规则 0.2 下须匹配判定 reliable_unique 才触发 S1 known-XRB；示意密度 100 deg⁻² 时 19 行均为 p_chance_too_high → insufficient；盲筛同 AT 2019wey；confidence=null → insufficient |
| EP240309a / EP J115415.8−501810 | CV 正样本（中极激变变星） | Xiao et al. 2025, A&A 701, A19；Potter et al. 2024, MNRAS 532, L21：EP/WXT 发现，白矮星自转 238.2 s（光学）/231 s（FXT），轨道约 3.76 h，Gaia 距离 309.5 pc，0.3–10 keV 光度约 2e32 erg/s | 不在本地 2026-11-16 至 11-18 WXT 源表内（事件发生于 2024-03-09）；原始 WXT/FXT 产品仍在保护期 | 对应体 SIMBAD 为中极激变变星；规则 0.2 下示意密度 100 deg⁻² 时 p_chance_too_high → insufficient；若得到 reliable_unique 则 S1 known-CV；无本地行可入库，当前只能作文献级对照 |

## 6. 说明

- 30 条案例均为 WXT-only 合成夹具，标签与得分只验证实现与规则自洽，不代表真实 EP 数据上的准确率。
- 三个真实源对照来自 docs/demo_c-real-validation-cn.md 的文档级核对；真实 WXT 源表的逐条重算另见 real_comparison_report.md（examples/demo_c_real_comparison.py 生成，confidence 仍为未定）。
- 原始 WXT 源表行在 confidence=null 时会给出 confidence_undetermined 并判 insufficient，这是 EPSC 确认包含概率前的预期行为。
