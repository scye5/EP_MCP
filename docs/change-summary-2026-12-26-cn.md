# 变更说明（2026-12-26）

## 1. 变更概要

- **仓库**：`EP_MCP`（`main` 分支），基线提交 `72dc5b7`（GitHub 远端 `origin/main`）
- **新增提交**：
  - `0b2d60f` Integrate Demo C 0.2, validation suite, web entry and Dec reports（93 个文件，+24425 / −119）
  - `398dc96` Store repo-relative input paths in Demo C gap audit report（2 个文件，+12 / −4）
- **合计**：93 个文件，+24433 / −119；工作树干净，尚未推送远端
- **变更性质**：把开发侧近期成果（Demo C 规则 0.2、真实数据验证、FXT 定位、WXT 标定、任务集、缺口审计、网页入口）与 GitHub 侧既有能力（TDIC 登录、HTTPS / 私有传输、Docker、NADC、`SessionRuntime`、运行时配置工具、`search_archive_evidence`）合并到同一 `main` 分支；只新增与修改文件，未删除任何原始文件与数据

## 2. 新增功能与模块

| 模块 | 主要文件 | 说明 |
| --- | --- | --- |
| Demo C 规则 0.2 | `src/ep_mcp/services/rule_engine.py`、`crossmatch.py`、`screening.py`、`screening_evaluation.py`、`models/screening.py`、`services/data/demo_c_rules.yaml` | S1–S3 仅在 `reliable_unique` 时触发，其余一律 `insufficient`；`confidence=0.90`，`pos_err` 统一为角分；规则版本 0.2 |
| Demo C 验证脚本 | `examples/demo_c_comparison.py`、`demo_c_real_comparison.py`、`demo_c_filled_comparison.py`、`demo_c_wxt_package.py`、`demo_c_three_source_validation.py`、`demo_c_permutation_control.py`、`demo_c_containment_assumption.py`、`demo_c_sensitivity.py`、`demo_c_preregistered_eval.py`、`demo_c_reproducibility.py`、`demo_c_wxt_support.py` | 真实 WXT 源表（1006 行）对照、三源（AT 2019wey、X Per、EP240309a）验证、置换/包含假设/敏感性/可复现性对照；产物在 `benchmarks/demo_c/` |
| FXT 事件定位 | `examples/fxt_event_locator.py` | 从 FXT 单源包定位候选体；产物在 `benchmarks/fxt_locator/` |
| FXT 官方源表匹配 | `examples/fxt_official_match.py` | 官方 FXT 源表 54 条与自定位 38 条在 10″ 内贪心一对一，得 18 对（夹角 1.24″–8.17″，中位 2.19″）；产物在 `benchmarks/fxt_src_match/` |
| WXT–FXT 误差标定 | `examples/wxt_error_calibration.py` | 以 FXT 最高 SNR 为锚点、FXTB 复核、约束 θ≤3×pos_err 且 |Δt|≤24 h；因 12-21~22 无同期 WXT 数据，当前输出 `not_computable_no_overlapping_wxt_detection`（空样本，脚本就绪）；产物在 `benchmarks/wxt_error_calibration/` |
| 任务级测试集 | `examples/evaluate_task_set.py`、`benchmarks/task_set/tasks.json` | 24 条任务与四项指标；产物 `benchmarks/task_set/evaluation_report.{md,json}` |
| 网页与 HTTP 入口 | `src/ep_mcp/web.py`、`web_ui.py`、`docs/web-entry-cn.md`、`tests/integration/test_web.py` | 同一进程提供浏览器页面、只读 JSON API、MCP Streamable HTTP；支持网页上传数据 |
| Demo B 协同观测信息包 | `examples/demo_b_context_package.py`、`docs/demo_b-cn.md`、`benchmarks/demo_b/context_package.json` | 信息包生成与文档 |
| 缺口审计 | `examples/demo_c_gap_audit.py`、`tests/integration/test_demo_c_gap_audit.py` | 按类别命中、定位残差、结构化缺口 G1–G7；产物 `benchmarks/demo_c/gap_audit_report.{md,json}`、`gap_audit_rows.csv` |
| 文档 | `docs/demo_c-cn.md`、`demo_c-preregistration-cn.md`、`demo_c-real-validation-cn.md`、`demo_c-wxt-package-cn.md`、`task_set-cn.md`、`web-entry-cn.md`、`demo_b-cn.md`、`progress-summary-2026-12-cn.md/.pdf` 及 `README.md` 链接 | 规则 0.2、验证结论、缺口与 12 月进度说明 |

## 3. 关键行为与策略变更

- MCP 工具数由 19 个增至 **23 个**（新增 `screen_ep_candidates`、运行时配置等），工具文档与 `/api/tools` 同步更新。
- **本地 stdio 演示允许 `fixture` 回放**（`ServerConfig`、`Offline` 提供者恢复 fixture 参数）；**HTTP 公开模式仍禁用所有合成数据源**，并隐藏 `screen_ep_candidates`。
- Demo C 捆绑的合成评测结果（带 `synthetic: true`）不再被合成拦截误伤；`ScreeningReport` 单独放行，仅用于评测展示。
- Demo B 与任务集脚本显式使用 `ServerConfig(ep_mode="fixture", archive_mode="fixture")`。
- 合并采用三方合并并保留两侧能力，冲突处 Demo C 相关文件统一取开发侧 0.2 版本。

## 4. 缺陷修复

- 清理合并冲突（服务器装配、工具注册、工具参考文档），`open_server(..., screening_repository=...)`、`Operations` 同步扩展。
- 修复 `screen_ep_candidates` 被误判为合成输出、Demo B/任务集因禁用合成模式而失败、工具计数仍写 19 的文档与测试不一致。
- `398dc96`：`benchmarks/demo_c/gap_audit_report.json` 原含本机绝对路径（`D:\86183\桌面\...`）与相对路径 `..\wxt_so_...csv`，改为仓库相对 POSIX 路径 / 仅保留文件名；`examples/demo_c_gap_audit.py` 同步加入 `_portable_path()`，后续重跑不再写出个人目录路径。

## 5. 验证结果

- 离线测试：30 passed、2 skipped；`test_demo_c_gap_audit.py` 修复后单独重跑 1 passed。
- 任务集：24/24、27/27、85/85 全部通过。
- 网页入口测试通过，23 个工具可用；`screen_ep_candidates` 在 CV-like、XRB-like、insufficient、excluded-AGN、excluded-flare 各类表现正常。
- Demo B 正常；`ruff` 检查通过。
- 三源真实数据重跑结果与上一版一致：全部 `insufficient`（CV 侧 EP240309a 为 `p_chance_too_high`，p=0.5286；XRB 侧 AT 2019wey 为 ambiguous×5、`p_chance_too_high`×14，X Per 为 `p_chance_too_high`×19）。

## 6. 已知问题与未完成事项

- 两处合并前即存在的测试失败未改动：`tests/integration/test_private_http.py::test_lease_isolation`（1 项）、`tests/integration/test_server_mcp.py`（21 项，旧 fixture 测试与新合成拦截策略冲突）。
- 线上 `EP_MCP_web_2026-12-22_v2` 仍为规则 0.1，尚未同步 0.2。
- 真实数据召回为 0，受输入缺口限制：G1 对应体 Gaia 星等（240 坐标）、G2 实测天区密度、G3 独立真值表、G7 线上同步与技术报告为高优先级；WXT–FXT 标定 12-21~22 源表未取得，不阻塞结题。
- WXT 源表 CSV 未入库（仅在本地），报告中只保留文件名；EP 原始数据与 FXT 包均未入库。

## 7. 仓库卫生

- 未包含 `.venv`、`node_modules`、`__pycache__`、`.pytest_cache` 等环境与缓存目录，也未包含 EP 原始数据与 FXT 单源包；受控 405 个文件中最大为 `uv.lock`（420 KB），仅一个 385 KB 的 PDF。
- 本地测试产生的 `.pytest_cache/`、`.ruff_cache/` 已被 `.gitignore` 忽略，不会推送。
- 历史中的 5.4 MB `AGN 判断/1806.04680v1.pdf` 只存在于旧 tag `v0.1.0b1` 与分支 `zzzzzzzz-cy-patch-1`，不在 `main` 树中，非本次新增。
- 未发现密钥、令牌、凭据或 `.env` 文件；`docs/progress-summary-2026-12-cn.md/.pdf` 随合并进入仓库，如不希望公开可在推送前移除。

## 8. 后续操作

```bash
cd C:\Users\86183\EP_MCP
git push origin main
```

建议之后统一在该仓库继续开发，避免开发侧与 GitHub 侧再次分叉。
