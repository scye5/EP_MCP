# MCP 工具和资源参考

服务器提供十个只读工具。使用 `tools/list` 获取权威的 JSON 参数和输出 schema。以下示例使用随附的合成案例。

| 工具 | 用途 | Fixture 模式参数 |
| --- | --- | --- |
| `list_ep_candidates` | 分页读取已处理快照，可按观测时间筛选 | `{"limit":2}` |
| `get_ep_candidate` | 获取一条规范化检测记录及其溯源 | `{"candidate_id":"SIM-001"}` |
| `validate_ep_measurements` | 验证元数据、产品引用、TA 记录及跨产品一致性 | `{"candidate_id":"SIM-001"}` |
| `search_catalog_counterparts` | 检索并排序 SIMBAD、NED 和 Gaia 的替代对应源 | `{"candidate_id":"SIM-001"}` |
| `search_xray_counterparts` | 搜索位置匹配的目录检测结果 | `{"position":{"ra_deg":2,"dec_deg":-4,"frame":"FK5_J2000"},"radius_arcsec":90}` |
| `get_historical_xray_constraints` | 获取已报告的 X 射线测量、覆盖范围和点源上限 | `{"position":{"ra_deg":2,"dec_deg":-4,"frame":"FK5_J2000"},"radius_arcsec":90}` |
| `search_gcn_context` | 按名称或提交时间窗口查找 Circulars | `{"name":"SIM-001"}` |
| `assess_stellar_flare` | 在恒星耀发假设下评估明确指定的对应源 | `{"candidate_id":"SIM-001","counterpart_id":"SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `assess_agn` | 在 AGN 假设下评估明确指定的对应源 | `{"candidate_id":"SIM-001","counterpart_id":"SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `vet_ep_candidate` | 执行综合调查并生成档案 | `{"candidate_id":"SIM-001"}` |

- 候选体列表可选接受 `window`，并返回本地分页游标。输入 `candidate_id` 用于选择活动快照中的一条检测记录。记录会分别保留 EP 的候选体源、SO、关联源和观测标识符。
- 目录搜索和候选体核查接受候选体 ID、规范化 `observation` 或位置。对于独立提供的位置，需提供帧匹配的 `search`，并包含 `radius_override_arcsec` 和 `rationale`。包含填充范围在内的最大锥形搜索半径为 3,600 角秒。
- 测量验证接受候选体 ID 或规范化观测数据。默认在本地验证 URL。将 `check_availability` 设为 `true`，可对符合条件的引用启用匿名 HEAD 检查。仅在获授权时提供 TA 记录。详细报告会指出策略默认值、已验证、推断、未解决、无法访问、已跳过及不一致的结果。
- 使用返回的 `alternatives` 标识符选择恒星或 AGN 评估目标。评估工具可通过 `snapshot_id` 重用核查快照。在候选体核查中，提供可选的 `history_counterpart_id`，可针对选定替代项单独请求历史点源证据。

## 结果和资源

读取 `structuredContent.status`，其值可能为 `ok`、`empty`、`partial`、`unavailable`、`invalid_input` 或 `error`。检查各服务商的单独结果，以了解覆盖范围、警告和后续页信息。部分结果仍可能包含科学证据。

读取 `ep://capabilities`，查看候选体数据源、本地快照可用性和可选实时访问状态。在同一连接中读取返回的 `details.uri` 所指向的详细 JSON。`result.report_sha256` 和 `result.dossier_sha256` 分别针对报告和档案资源的确切字节计算。结果存储最多保留 16 条结果，总计不超过 16 MiB，单条结果不超过 8 MiB。结果在被逐出或连接关闭时过期。[科学工作流](scientific_workflow-cn.md)
