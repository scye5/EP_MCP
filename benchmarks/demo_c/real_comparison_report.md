# Demo C 真实 WXT 源表对照结果

- 源表：`wxt_so_2026-11-16_2026-11-19(2).csv`（总 1236 行；type=source 1006 行，60 个 obs_id）
- 规则版本：`0.2`；数据：`synthetic=false`
- 入口：MCP screen_ep_candidates (in-memory session, custom real-data repository)
- 关键口径：`pos_err` 为角分、源表未注明包含概率，所有行 `confidence=null`；局地源密度不在表内，`local_density_per_deg2=null`；源表无硬度、数值光变与光谱。

## 1. 源表概览

| 项目 | 数量 |
| --- | --- |
| 总行数 | 1236 |
| type=arm | 27 |
| type=cosmic_ray | 194 |
| type=no_match | 9 |
| type=source | 1006 |
| type=source 去重 src_name | 1006 |
| type=source 唯一 obs_id | 60 |
| tags 含 known_source | 996 |
| tags 含 stellar_flare | 187 |
| pos_err（角分）最小 / 中位 / 最大 | 1.806 / 2.624 / 3.559 |

### category 分布（type=source）

| category | 行数 |
| --- | --- |
| Star | 344 |
| AGN | 222 |
| XRB | 140 |
| Cluster of Galaxies | 106 |
| SNR | 92 |
| Unverified | 49 |
| Galaxy | 23 |
| CV | 14 |
| Pulsar | 13 |
| Nova | 2 |
| Unclassified | 1 |

### XRB / CV / AGN 参考对应体覆盖

| category | 行数 | 唯一 SIMBAD 名 | 有参考位置 r_ra/r_dec | 含 stellar_flare 标签 |
| --- | --- | --- | --- | --- |
| XRB | 140 | 19 | 139 | 0 |
| CV | 14 | 9 | 13 | 0 |
| AGN | 222 | 72 | 220 | 0 |

## 2. 模式 A：按源表原样入库（保留参考对应体、SIMBAD 分类与耀发标签）

数据集 `ep-wxt-2026-11-16_2026-11-19-as-reported`，共 1006 行。

| 标签 | 行数 |
| --- | --- |
| insufficient | 1006 |

匹配判定分布：confidence_undetermined×1006；硬规则命中：none×1006。

| 源表分组 | 行数 | 源表期望标签 | 实际标签分布 | 期望命中 |
| --- | --- | --- | --- | --- |
| 源表 category=XRB | 140 | known-XRB | insufficient×140 | 0/140 |
| 源表 category=CV | 14 | known-CV | insufficient×14 | 0/14 |
| 源表 category=AGN | 222 | excluded-AGN | insufficient×222 | 0/222 |
| 源表 tags 含 stellar_flare | 187 | excluded-flare | insufficient×187 | 0/187 |
| 源表无类型标签（Star/SNR/Cluster/... 非耀发） | 443 | 无（不参与打分） | insufficient×443 | - |

有源表期望的 563 行中命中 0 行；给出 XRB-like/CV-like/ambiguous-type/known-* 的行共 0 行（无）。

## 3. 模式 B：盲筛（剥去已知标签、分类与对应体，只留位置/误差/通量/显著性/时间）

数据集 `ep-wxt-2026-11-16_2026-11-19-blind`，共 1006 行。

| 标签 | 行数 |
| --- | --- |
| insufficient | 1006 |

匹配判定分布：confidence_undetermined×1006；硬规则命中：none×1006。

| 源表分组 | 行数 | 源表期望标签 | 实际标签分布 | 期望命中 |
| --- | --- | --- | --- | --- |
| 源表 category=XRB | 140 | known-XRB | insufficient×140 | 0/140 |
| 源表 category=CV | 14 | known-CV | insufficient×14 | 0/14 |
| 源表 category=AGN | 222 | excluded-AGN | insufficient×222 | 0/222 |
| 源表 tags 含 stellar_flare | 187 | excluded-flare | insufficient×187 | 0/187 |
| 源表无类型标签（Star/SNR/Cluster/... 非耀发） | 443 | 无（不参与打分） | insufficient×443 | - |

有源表期望的 563 行中命中 0 行；给出 XRB-like/CV-like/ambiguous-type/known-* 的行共 0 行（无）。

## 4. 三个文献验证源在真实表内的重算结果

| 源 | 表内行数 | obs 数 | pos_err（′） | flux（erg/cm²/s） | 显著性 | category/classification | 原样模式标签 | 盲筛标签 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| AT 2019wey | 19 | 19 | 1.98–2.43 | 1.64e-10–4.06e-10 | 9.004–33.005 | XRB / LMXB | insufficient×19 | insufficient×19 |
| X Per | 19 | 19 | 2.32–3.04 | 1.66e-11–7.21e-11 | 5.56–13.636 | XRB / HMXB | insufficient×19 | insufficient×19 |
| EP240309a | 0 | - | - | - | - | - | - | - |

## 5. 结论

- 真实表 1006 条 type=source 在 confidence=null 下全部进入 confidence_undetermined：匹配层不换算 σ、不算 P_chance/P_id，也不做对应体匹配。
- 规则 0.2 要求 S1-S3 仅在匹配判定为 reliable_unique 时触发；confidence=null 时匹配判定为 confidence_undetermined，因此 187 条 stellar_flare 与 140 条 XRB、14 条 CV、222 条 AGN 均无法进入硬规则，模式 A 1006 行全部 insufficient。（规则 0.1 时 S3 不检查匹配质量，曾把 187 条 stellar_flare 判为 excluded-flare。）
- 模式 B 盲筛 1006 行全部 insufficient，XRB-like/CV-like/ambiguous-type/known-* 均为 0，未出现任何类型假阳性。
- 当前瓶颈：confidence=0.90 已由 EPSC 确认，但参考对应体只有位置与分类、没有 Gaia 星等，无法计算 LR 与 P_id，补值视图（filled_comparison_report）中也没有任何一行达到 reliable_unique；叠加实测局地密度、硬度/光变/光谱缺失，Demo C 对真实行保持全 insufficient 的拒判。

## 6. 口径与限制

- 源表按 type=source 取 1006 行（60 个 obs_id），cosmic_ray/arm/no_match 230 行不进入筛选。
- pos_err（角分）×60 转为 radius_arcsec；confidence 一律 null，不采用 0.9 默认值。
- 局地源密度不在表内，local_density_per_deg2 置 null；将来填写 confidence 时必须补实测密度。
- xray 仅 flux，无 hardness_ratio、duration_ks、flickering 与光谱；参考对应体仅由 r_ra/r_dec 与 simbad_name/category/classification 组成，未重新查询外部档案。
- 源表期望标签由 category/classification/tags 推出，不是本机独立认证的专家真值；盲筛已剥离这些字段。
- 原始 CSV 不入库；脚本通过 --csv 读取，逐行明细写入 real_comparison_rows.csv。
