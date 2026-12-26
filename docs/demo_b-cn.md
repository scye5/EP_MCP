# Demo B：暂现源上下文与协同观测信息包（最小示例）

对应申请书 3.5 节 Demo B 与 4.4 节 2026 年 12 月节点：输入一个 EP 新候选源，由 Agent 获取结构化事件信息，组合对应体、历史高能、GCN 与 EP 观测/覆盖信息，形成可供 WFST、ZTF、SVOM 等设施使用的协同观测信息包。本示例只使用本仓库已有的只读 MCP 工具，不新增适配器、不接入外部在线服务。

## 实现

- 脚本：`examples/demo_b_context_package.py`
- 运行方式：

```bash
.venv/Scripts/python.exe examples/demo_b_context_package.py
```

脚本在内存中启动 fixture 模式的 `ep-mcp` 服务，通过真实 MCP 客户端会话依次调用 8 个工具，全部调用记录写入 `benchmarks/demo_b/context_package.json`：

| 顺序 | 工具 | 作用 |
| --- | --- | --- |
| 1 | `list_ep_candidates` | 列出本地候选快照，确认目标候选（默认 `SIM-001`） |
| 2 | `get_ep_candidate` | 取结构化事件信息：标识、位置与误差半径、时间、通量、provenance |
| 3 | `search_catalog_counterparts` | 取 SIMBAD/NED/Gaia 对应体候选与匹配摘要 |
| 4 | `search_xray_counterparts` | 在 90″ 半径内检索 X 射线巡天对应体 |
| 5 | `get_historical_xray_constraints` | 取历史高能观测约束与分组 |
| 6 | `search_gcn_context` | 按名称检索公开 GCN Circular |
| 7 | `search_fxt_observations` | 读取 FXT 后随观测记录（示例使用 fixture 捕获 `source_id=1`） |
| 8 | `check_ep_coverage` | 查询该位置在指定窗口的公开 FXT 覆盖几何 |

## 输出结构

`benchmarks/demo_b/context_package.json` 包含：

- `context.candidate`：候选标识、天球位置、`pos_err`（角分）、`reported_radius_arcsec`、`adopted_radius_arcsec`、观测时间、通量与 provenance。
- `context.counterparts`：对应体数量、标识符列表与各目录查询状态。
- `context.xray_surveys` 与 `context.historical_xray`：巡天查询状态、历史测量数量与分组。
- `context.gcn`：查询提供方与公告条目。
- `context.fxt_followup`：FXT 指向与源测量记录、`response_sha256`。
- `context.ep_public_coverage`：覆盖状态、匹配观测数、覆盖时长、窗口列表与 provenance。
- `handoff`：供后续设施使用的目标位置、半径与历元。
- `tool_calls`：8 次调用的工具名、状态与 `synthetic` 标记。
- `limitations`：本示例的数据边界说明。

## 边界与注意事项

1. 全部返回为仓库内置合成 fixture 的回放（`synthetic: true`），不是真实 EP 观测，也不是 NADC 在线 MCP 的真实查询结果；`context_package.json` 中每个调用都保留 `synthetic` 标记与工具状态。
2. 申请书 Demo B 中的 SIMBAD/NED、Gaia、AllWISE、LAMOST 等上下文由 NADC 既有 MCP 提供，本仓库只负责 EP 侧工具；本示例用仓库内对应体工具做占位演示，未实际编排外部 NADC MCP。
3. `check_ep_coverage` 当前返回的是公开归档的已观测几何（`mode: observed`），不是未来观测计划；仓库目前没有单独的观测计划工具，Demo B 的“未来计划”部分暂以公开覆盖窗口代替。
4. `search_fxt_observations` 使用 fixture 捕获的 `source_id=1`，与 `SIM-001` 的 `source_id=00023` 并不对应，这是合成夹具的占位关系，不代表真实关联。
5. 信息包只汇总信息与 provenance，不做科学结论、不生成 ToO 提案、不触发任何外部动作。
