# MCP 工具与资源

调用 `tools/list` 获取当前会话的工具与参数。可用操作取决于部署、权限和数据源。匿名会话只能使用公开查询分支。

## 观测、通报与科学核查

| 工具 | 用途 |
| --- | --- |
| `check_ep_coverage` | 按坐标和时间查 WXT 或 FXT 视场覆盖 |
| `search_ep_fxt` | `observations` 查观测，授权后可用 `measurements` 查源表测量 |
| `get_ep_observation` | 用 ObsID 和探测器查 WXT 版本，或凭授权读取 SO 详情 |
| `get_ep_products` | `inventory` 查清单，`manifest` 查产品引用。授权操作包括 `metadata` 和 `processed`，后者可读三级光变和能谱 |
| `search_ep_alerts` | 在已配置的 WXT Notice 数据中按触发时间、天区和信噪比搜索 |
| `get_ep_alerts`<br>`search_gcn_context` | 前者查 GCN Circular 和 ATel，后者按名称或时间窗查 GCN 上下文 |
| `search_archive_evidence` | 按位置查询 `rosat_2rxs`、`allwise`、`alerts` 或 `hiligt`，缓存摘要仅作线索 |
| `search_xray_counterparts`<br>`get_historical_xray_constraints` | 查历史 X 射线对应源，核对指定位置的测量和上限 |
| `validate_ep_measurements` | 检查字段、单位、标识符和产品引用。可选 `check_availability` 发起匿名 HEAD 请求 |
| `search_catalog_counterparts`<br>`vet_ep_candidate` | 查找可能的对应源或生成综合报告。可传候选体 ID、标准化观测或坐标 |
| `assess_stellar_flare`<br>`assess_agn` | 对选定的对应源评估恒星耀发或 AGN 假设 |

组合工具使用 `action` 和 `query`。例如调用 `get_ep_products` 查公开清单

```json
{"action":"inventory","query":{"target_name":"EP241101a"}}
```

`target_name` 和 `obs_id` 二选一。按 `next_offset` 翻页，将确认的 `manifest_queries` 条目原样放入 `action="manifest"` 的 `query`，保留观测号和版本的前导零。查询 ESA EPSA 时在 `query` 内设 `backend="astroquery"`。

`search_ep_fxt` 的 `observations` 操作使用 `position` 和 `window` 查点覆盖。ESA 锥形查询用 `position` 和 `radius_arcsec`，省略 `window`。仅凭坐标调用 `vet_ep_candidate` 时，在 `search` 中注明 `radius_override_arcsec` 和 `rationale`。

## 快照、授权数据与会话

| 工具 | 用途 |
| --- | --- |
| `list_ep_candidates`<br>`get_ep_candidate` | 分页查看当前快照或按 `candidate_id` 读取单条记录 |
| `screen_ep_candidates` | 按版本化规则筛选 XRB-like 和 CV-like 候选体 |
| `list_ep_transient_candidates`<br>`list_recent_wxt_detections` | 按观测窗口查询候选体，或按入库时间增量读取 WXT 探测 |
| `resolve_ep_target`<br>`get_ep_first_observation` | 解析目标名或按 `source_id` 查询首次记录 |
| `search_wxt_observations`<br>`search_wxt_history` | 查 WXT 指向或指定天区内的历史探测 |
| `list_pipeline_no_match_history` | 按观测开始时间查流水线 no_match 记录，窗口最长 24 小时 |
| `get_ep_ta_reviews` | `history` 查单个 SO 的复核历史，`latest` 查最多 100 个 SO 的最近决定 |
| `get_ep_measurement_history` | 按候选体汇集 WXT 历史、TA、FXT 和可用的三级产品样本，检查缺项与分页 |
| `get_runtime_config`<br>`set_runtime_config`<br>`reset_runtime_config` | 查看、切换或恢复当前会话模式。切换时按提示选择是否清除缓存 |

## 读取结果

检查 `structuredContent.status`。`ok` 表示本次查询完成，`empty` 表示范围内无匹配，`partial` 仍有可用结果。查看 `warnings`、各数据源状态及翻页字段。`unavailable`、`invalid_input` 和 `error` 分别提示数据不可用、参数有误和执行失败。

在同一会话中用 `resources/read` 读取 `details.uri`。大结果可从 `details.transfer.first_uri` 开始，沿 `next_uri` 读取至空值。逐块 Base64 解码，按序拼接后一次性用 zlib 解压，核对传输信息中的 SHA-256。缓存淘汰或会话结束后链接失效。

匿名客户端可在 `tools/list` 的 `params._meta` 中设 `"bao.ac.cn/ep-tool-output-schemas": true` 获取输出模式，或设 `"bao.ac.cn/ep-tool-pages": true` 每页读取四个工具。将 `nextCursor` 传给下一次请求的 `params.cursor`。
