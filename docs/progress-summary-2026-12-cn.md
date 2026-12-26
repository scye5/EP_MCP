# EP_MCP 阶段工作小结（2026-12-16 至 2026-12-24）

日期：2026-12-24。范围：国科大研启计划「面向时域天文学的 MCP 服务构建与协同观测应用研究」承接阶段，对应申请书 2026 年 12 月节点（MCP 服务与 Demo 验证），并提前完成 2027 年 1 月任务集评测。全部改动只新增副本与文件，未删除原始文件与数据。

## 一、总体完成情况

| 申请书节点 | 状态 | 依据 |
| --- | --- | --- |
| 2026-09—10 数据模型与服务框架 | 已完成 | 19 个只读 MCP 工具，stdio 与 Streamable HTTP 双入口 |
| 2026-11 数据服务与联网适配 | 已完成 | Gaia、SIMBAD、GCN、X 射线巡天、FXT 覆盖等适配器 |
| 2026-12 Demo B / Demo C 验证 | 已完成 | Demo B 最小示例；Demo C 合成集 30 条全 PASS，真实 WXT 源表 1006 条双口径对照 |
| 2027-01 任务集评测（24 条、四项指标） | 提前完成 | 四项指标均 100%（27/27 步骤、85/85 字段、24/24 任务） |
| 2027-01—02 技术报告、总结与验收材料 | 待做 | 尚未撰写 |

## 二、本段完成的五件事

### 1. Demo C 筛选器与 WXT-only 契约（12-16）

- 完成 screening 数据模型、贝叶斯交叉匹配、F00–F12 特征、YAML 规则引擎（S1–S4 硬规则 + 16 条计分规则），接入第 19 个 MCP 工具 `screen_ep_candidates`；30 条合成评测集标签 30/30 一致，8 项指标全 PASS。
- 按申请书「EP 软 X 射线单一载荷 WXT」重构为 WXT-only，重造 30 条合成数据集（含低密度正样本、密集场拒判、180″/280″ 鲁棒性对），评测仍全 PASS。
- 定位包含概率 `confidence` 改为可空：为 `null` 时不做对应体匹配、不计算 `P_chance` 与 `P_id`、强制 `insufficient`；**不得以默认 0.9 代替未知口径**。

### 2. Demo B、任务集与真实 WXT 源表对照（12-19 至 12-21）

- 新增 Demo B 最小示例（`examples/demo_b_context_package.py`，纯用现有只读 MCP 工具）与 24 条任务级测试集（`benchmarks/task_set/`），四项指标 100%。
- 修复 Demo C 科学价值的视差距离单位错误（`1000.0/parallax_mas` → `1.0/parallax_mas` kpc），消除与 F05 特征不一致。
- 新增 `examples/demo_c_comparison.py`（合成集逐条对照，30/30 标签一致）与 `examples/demo_c_real_comparison.py`（真实 WXT 表「按源表原样 / 盲筛」双口径，1006 条 `type=source`）。
- 整理精简交付包 `EP_MCP_交付_2026-12-21`（150 文件、2.5 MB，含 wheel 与 8 个测试文件 47 项通过）。

### 3. 网页与 HTTP MCP 入口上线（12-22）

- 新增 `ep-mcp-web`（Starlette + uvicorn）：中文交互页面、`/api/screen`、`/api/tools`、`/api/meta`、`/healthz`、`/mcp`（Streamable HTTP）。
- 线上地址：`https://ep-candidate-vetting-00014.app.workbuddy.host/?sharecode=5U4CCMYLYS`（MCP 端点 `.../mcp?sharecode=5U4CCMYLYS`），fixture 只读模式。
- 部署中定位并修复三个问题：平台 `$PORT` 注入自动绑定 `0.0.0.0`；页面 MCP 地址保留 `sharecode`；页面脚本误读 `data.result.rows` 改为 `data`（无头浏览器复验 30 行、19 工具）。首次失败部署副本保留未删。

### 4. 五项科学验证与 `pos_err` 口径确认（12-22 至 12-23）

- 置换对照：标签置换 2000 次 p=0.0005，对应体错排 200 次 p=0.004975（观测 1.00 对零分布均值 0.234 / 0.306）。
- 可复现性：两次独立 MCP 会话 canonical 结果逐字节一致（含 SHA256 记录）。
- 敏感性：合成集 58 个情景、10 个标签翻转；真实表包含概率 9 情景。
- 预注册协议冻结（`prereg-v1`）：真值表来源、按源去重、Wilson 区间、混淆矩阵、precision@k 与分析口径在查看真实结果前写定。
- 用户确认 `pos_err` 为角分、90% 包含半径（`confidence=0.90`）后，全部报告重跑：原样视图标签 `known-XRB×139 / known-CV×13 / excluded-AGN×220 / excluded-flare×187 / insufficient×447`，期望命中 559/563；匹配判定 `ambiguous×90 / no_counterpart×64 / p_chance_too_high×852`。密度 10/100/1000 deg⁻² 不改标签，只把匹配判定从 `ambiguous×942` 过渡到 `p_chance_too_high×942`。
- 新增 WXT 产品包解析链路（`examples/demo_c_wxt_package.py`）：7 包解析出 5 条源检测，硬度比（2–4 / 0.5–2 keV）0.197–0.854，含 `sN.lc` 光变统计；原样与补值视图均全 `insufficient`（包内无对应体与真值）。

### 5. FXT 事件表定位与双探测器一致性（12-24）

- 核对 `FXT_1224.zip`：与旧 `FXT.zip` 39 个文件中 29 个 SHA256 相同；仅 EP261220b 换版本后缀，事件数、曝光、时间一致；平台该层无官方源表。
- 纠正此前判断：`EVENTS` 扩展头带表列 TAN WCS（`TCTYP7/8 = RA---TAN/DEC--TAN`，`TCRPX = 300.5`，`CRVAL = RA_PNT/DEC_PNT`，`CDELT = ∓0.00268574 deg/pixel ≈ 9.67″/pixel`），`X/Y` 列可直接投影到天球。
- 新增 `examples/fxt_event_locator.py`（含集成测试）：只读解包、投影、分箱平滑峰检测、FXTA/FXTB 配对。4 个观测的最亮主源两探测器位置差 0.9″、1.9″、2.4″、4.2″（中位 2.4″）；2RXS J171234.9+710741 主源与星表名坐标差 4.7″/3.4″。
- 该脚本为自写简单检测，不是 EP-FXT 官方管线，不给显著性、流量与定位误差。

## 三、交付物清单

| 类别 | 文件 |
| --- | --- |
| 入口与页面 | `src/ep_mcp/web.py`、`web_ui.py`、`docs/web-entry-cn.md` |
| Demo C 核心 | `services/crossmatch.py`、`screening_evidence.py`、`rule_engine.py`、`data/demo_c_rules.yaml` |
| 验证脚本 | `examples/demo_c_{comparison,real_comparison,permutation_control,reproducibility,sensitivity,containment_assumption,filled_comparison,preregistered_eval,wxt_package}.py` |
| 报告 | `benchmarks/demo_c/*`（对照、补值、敏感性、置换、可复现、WXT 包）、`benchmarks/task_set/*`、`benchmarks/fxt_locator/*` |
| 文档 | `docs/demo_c-cn.md`、`demo_c-real-validation-cn.md`、`demo_c-wxt-package-cn.md`、`demo_c-preregistration-cn.md`、`demo_b-cn.md`、`task_set-cn.md`、`epsc-open-questions-cn.md`、`limitations-cn.md` |
| 打包 | `dist/ep_mcp_server-0.1.0b1-py3-none-any.whl`（独立 venv 安装验证通过）、交付包 `EP_MCP_交付_2026-12-21` |

## 四、口径与限制

- 真实 WXT 表的补值视图使用已确认的 `confidence=0.90`、局地源密度 100 deg⁻² 为示意值（非实测）；盲筛仍全 `insufficient`，不报告准确率。
- 852 + 90 条匹配判定不佳的候选中，有 552 条仍被硬规则给出非 `insufficient` 标签；是否收紧为仅 `reliable_unique` 才触发硬规则，等决定。
- 网格密度 10–1000 deg⁻² 不改变标签，只改变匹配判定；`sigma_sys` 为默认 0.2″，圆对称假设无法用单值 `pos_err` 检验，只能做敏感性并声明。
- 独立真值表尚未建立；拟用 SIMBAD 按坐标独立查询生成（协议允许），不得用源表标签反推。
- WXT 源表（11-16 至 11-19）与 FXT 观测（12-20 至 12-22）时间、天区均不重合，不能做同源残差标定；需同期 WXT 源表。
- 线上页面为 fixture 只读演示，真实表格未上线，无登录与限流。

## 五、下一步

1. 生成 SIMBAD 独立真值表并按 `prereg-v1` 跑预注册评测，产出混淆矩阵与 precision@k。
2. 补 `sigma_sys_arcsec` 敏感性（0/0.2/1/2/5″）与归一化残差尾部分布检验。
3. 等同期 WXT 源表或 WXT 单源包，再用本批 FXT 做源层匹配。
4. 撰写技术报告与课程汇报材料，最终同步交付包与线上页面。

## 六、可直接转发的简短版

> 12 月 16 日至 24 日完成：Demo C 筛选器与 WXT-only 重构（30 条合成集全 PASS）；Demo B 示例与 24 条任务集评测四项指标 100%；真实 WXT 源表 1006 条双口径对照；网页与 HTTP MCP 入口上线（fixture 只读）并修复三个部署问题；五项科学验证（置换、逐字节复现、敏感性、包含概率、预注册协议）；WXT 产品包硬度比与光变解析；按确认的 `pos_err` 90% 置信口径重跑全部报告；FXT 事件表建立 TAN WCS 定位，FXTA/FXTB 主源一致性 0.9″–4.2″。剩余为独立真值表、同期 WXT–FXT 配对与技术报告。
