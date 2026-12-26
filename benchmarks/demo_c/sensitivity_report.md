# Demo C 阈值敏感性扫描（合成评测集）

- 数据集：`demo-c-evaluation-v1`；规则版本 `0.2`；基线准确率 0.9333（28/30）；基线标签分布：CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10

| 参数 | 取值 | 准确率 | 命中/总数 | 相对基线翻转 | 标签分布 |
| --- | --- | --- | --- | --- | --- |
| `localization.radius_scale` | 0.2 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `localization.radius_scale` | 0.5 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `localization.radius_scale` | 0.7 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `localization.radius_scale` | 0.8 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `localization.radius_scale` | 0.9 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `localization.radius_scale` | 1.1 | 0.8667 | 26/30 | 2 | CV-like×8, XRB-like×6, excluded-AGN×2, excluded-flare×2, insufficient×12 |
| `localization.radius_scale` | 1.25 | 0.8333 | 25/30 | 3 | CV-like×8, XRB-like×6, excluded-AGN×2, excluded-flare×1, insufficient×13 |
| `localization.radius_scale` | 1.5 | 0.6000 | 18/30 | 10 | CV-like×6, XRB-like×2, excluded-AGN×2, insufficient×20 |
| `localization.radius_scale` | 1.8 | 0.3333 | 10/30 | 18 | CV-like×2, insufficient×28 |
| `localization.confidence` | 0.68 | 0.6333 | 19/30 | 9 | CV-like×7, XRB-like×2, excluded-AGN×2, insufficient×19 |
| `localization.confidence` | 0.8 | 0.8333 | 25/30 | 3 | CV-like×8, XRB-like×6, excluded-AGN×2, excluded-flare×1, insufficient×13 |
| `localization.confidence` | 0.95 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `localization.confidence` | 0.99 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `field.density_scale` | 0.1 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `field.density_scale` | 0.5 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `field.density_scale` | 2.0 | 0.6000 | 18/30 | 10 | CV-like×6, XRB-like×2, excluded-AGN×2, insufficient×20 |
| `field.density_scale` | 5.0 | 0.2667 | 8/30 | 20 | insufficient×30 |
| `field.density_scale` | 10.0 | 0.2667 | 8/30 | 20 | insufficient×30 |
| `field.density_scale` | 100.0 | 0.2667 | 8/30 | 20 | insufficient×30 |
| `crossmatch.k_match` | 1.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.k_match` | 1.5 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.k_match` | 2.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.k_match` | 2.5 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.k_match` | 3.5 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.k_match` | 4.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.k_match` | 5.0 | 0.6333 | 19/30 | 9 | CV-like×4, XRB-like×3, excluded-AGN×2, excluded-flare×2, insufficient×19 |
| `crossmatch.sigma_sys_arcsec` | 0.05 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.sigma_sys_arcsec` | 0.5 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.sigma_sys_arcsec` | 1.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.sigma_sys_arcsec` | 3.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.p_chance_max` | 0.05 | 0.2667 | 8/30 | 20 | insufficient×30 |
| `crossmatch.p_chance_max` | 0.1 | 0.3000 | 9/30 | 19 | excluded-AGN×1, insufficient×29 |
| `crossmatch.p_chance_max` | 0.2 | 0.6000 | 18/30 | 10 | CV-like×3, XRB-like×3, excluded-AGN×2, excluded-flare×2, insufficient×20 |
| `crossmatch.p_chance_max` | 0.3 | 0.8667 | 26/30 | 2 | CV-like×7, XRB-like×7, excluded-AGN×2, excluded-flare×2, insufficient×12 |
| `crossmatch.p_chance_max` | 0.4 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.p_chance_max` | 0.6 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.p_chance_max` | 0.7 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.p_chance_max` | 0.8 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `crossmatch.p_id_reliable` | 0.5 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `crossmatch.p_id_reliable` | 0.8 | 0.9667 | 29/30 | 1 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×3, insufficient×9 |
| `crossmatch.p_id_reliable` | 0.95 | 0.6000 | 18/30 | 10 | CV-like×6, XRB-like×2, excluded-AGN×2, insufficient×20 |
| `crossmatch.p_id_reliable` | 0.99 | 0.2667 | 8/30 | 20 | insufficient×30 |
| `scoring.score_high` | 50.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.score_high` | 60.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.score_high` | 65.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.score_high` | 75.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.score_high` | 80.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.score_candidate` | 30.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.score_candidate` | 40.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.score_candidate` | 60.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.completeness_min` | 0.1 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.completeness_min` | 0.2 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.completeness_min` | 0.3 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.completeness_min` | 0.5 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.type_ambiguity_margin` | 1.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.type_ambiguity_margin` | 5.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.type_ambiguity_margin` | 25.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |
| `scoring.type_ambiguity_margin` | 40.0 | 0.9333 | 28/30 | 0 | CV-like×8, XRB-like×8, excluded-AGN×2, excluded-flare×2, insufficient×10 |

## 说明

- 单参数逐一扰动（OAT）：每次只改一项数据集属性（定位半径缩放、confidence、密度缩放）或规则参数（匹配/计分阈值），其余保持当前值；
- label_accuracy 与观测标签对比，只说明 30 条合成案例距规则边界的远近，不代表真实数据准确率；
- 翻转数依赖合成案例的构造，不用于外推阈值优劣或重新标定阈值；
