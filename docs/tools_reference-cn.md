# MCP 工具和资源参考

使用 `tools/list` 获取只读工具的 JSON 参数和输出 schema。

| 工具 | 用途 | 参数示例 |
| --- | --- | --- |
| `check_ep_coverage` | 检查指定天区位置是否落入公开归档的 FXT 或 WXT 观测视场 | `{"instrument":"FXT","ra_deg":2,"dec_deg":-4,"start_time":"2026-01-01T00:00:00Z","end_time":"2026-01-01T00:10:00Z"}` |
| `get_data_product_reference` | 查询 EP 公开归档产品的元数据和内容链接 | `{"instrument":"WXT","obs_id":"00000000001","level":3,"detnam":"CMOS01","version":"01","product_type":"PHA"}` |
| `search_fxt_observations` | 按位置或 EP 源 ID 搜索 FXT，或按位置与时间查询公开覆盖 | `{"source_id":1}` |
| `get_ep_observation` | 用 SO ID 查询获授权的 WXT 候选体详情。使用 ObsID 与探测器可查询版本导航 | `{"so_id":3181276}` |
| `list_ep_candidates` | 分页读取已处理快照，可按观测时间筛选 | `{"limit":2}` |
| `list_ep_transient_candidates` | 按时间和可选天区锥形范围查询获授权的 WXT/SY01 探测候选 | `{"start":"2025-08-02T00:00:00Z","end":"2025-08-03T00:00:00Z","cone":{"center":{"ra_deg":303.321,"dec_deg":24.814,"frame":"FK5_J2000"},"radius":0.15,"unit":"deg"}}` |
| `search_ep_alerts` | 搜索 EP 原生告警。当前 Swagger 契约未提供该操作 | `{"window":{"start":"2025-08-02T10:20:00Z","end":"2025-08-02T11:10:00Z"}}` |
| `get_ep_alerts` | 按 ObsID 查询 EP 原生告警。当前 Swagger 契约未提供该操作 | `{"obs_id":"06800000790"}` |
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

## EP 公开观测覆盖

输入 ICRS 赤经和赤纬（单位为度）以及最长 30 天的左闭右开时间区间。两端时间均须带时区，工具将其转换为 UTC。使用 `--ep-coverage-mode live` 启用匿名查询。 [配置](configuration-cn.md)

- `result.coverage` 返回裁剪到查询区间的探测器观测窗口，并保留 ObsID 字符串的前导零。查询范围为 `public_data`。空结果的覆盖状态为 `unknown`。
- `covered_wall_time_s` 是整个查询的窗口并集时长，重叠窗口只计一次。各页返回同一汇总值。 `effective_exposure_s` 为 null。
- `result_complete` 描述所选公开记录的几何完备性。查看 `missing_geometry_count` 和独立的 `page.has_more`。请求下一页时保留原参数及页大小，并将 `page.next_cursor` 作为 `cursor` 传入。
- 当 `result.coverage` 为 null 时，查看 `result.status` 区分本地未收录、访问拒绝、游标失效、查询过宽或服务不可用等情况。

## EP 公开产品引用

输入保留前导零的 11 位 `obs_id` 字符串。精确查询还需要以下筛选条件。只提供已知字段时，工具会在 `result.missing_selectors` 列出缺项，并在 `result.detail` 提供追问时可用的说明。参数齐全后才查询归档。

| 字段 | 含义与选项 |
| --- | --- |
| `instrument` | EP 载荷，`FXT` 或 `WXT`。 |
| `level` | 产品归档层级。FXT Level 1 提供 `EVT`（事件列表）。Level 2 包括 `PDS`（功率谱）、`EXPO`（曝光图）、`IMG`（图像）及对应的 PNG 预览。Level 3 包括 `LC`（光变曲线）、`IMG`（图像）、`PHA`（能谱）、响应文件、有效时间区间、曝光图及部分 PNG 预览。WXT 支持 Level 3。 |
| `detnam` | 探测器名。FXT 选 `FXTA` 或 `FXTB`，WXT 使用归档中的确切 `CMOSnn` 名称。 |
| `version` | 指定观测和探测器的确切选择版本，FXT 对应 HLver。用字符串保留前导零，例如已确认的 `"01"`。`archive_version` 是响应中的另一字段。公开清单接口无法仅凭 Obs ID 枚举可用版本。 |
| `product_type` | 与层级匹配的产品短代码。例如 FXT Level 2 的 `PDS`（功率谱），或 Level 3 的 `LC`（光变曲线）、`IMG`（图像）、`PHA`（能谱）、`ARF`（有效面积响应）、`RMF`（能量重分布矩阵）。 |

提示中的选项是公开 API 支持的组合。实际可用性取决于该次观测、探测器、版本和公开状态。结果保留文件名、字节数、MD5、选择版本、归档版本、访问范围及 EP 提供的 `content_url`，引用地址 `citation_url` 为 null。工具仅查询清单 JSON。将同一组参数放入 `validate_ep_measurements` 的可选 `product_manifest` 输入，可在测量报告中附上匹配观测的清单页及其溯源。 [配置](configuration-cn.md)

## FXT 搜索和 WXT 观测版本

获授权的 FXT 搜索接受 `position`（赤经、赤纬和坐标系）或数值型 EP `source_id`。结果分别列出指向记录、已识别的源测量及无法分类的记录。仅对明确提供通量的源测量返回原始通量。提供位置与带时区的 `window` 时，改用公开几何覆盖接口，结果包含观测窗口和分页信息。WXT 版本导航需要 `instrument: "WXT"`、`obs_id` 和 `detnam`。按 ObsID 查询完整观测元数据仍待接口确认。 [配置](configuration-cn.md)

## WXT 候选体查询

输入带时区、精确到整秒的 `start` 和 `end`，以及可选的 `cone`。上游使用最长三天的 UTC 开区间。结果保留原始类型的候选体 `id`、关联源 `source_id`、单独提供的 `so_id` 及字符串 `obs_id`。上游响应无分页。超过单次内嵌限制时，从 `details.uri` 读取完整结果。状态筛选和公开发布规则仍待接口确认。 [配置](configuration-cn.md#获授权的-wxt-候选体查询)

## 结果和资源

读取 `structuredContent.status`，其值可能为 `ok`、`empty`、`partial`、`unavailable`、`invalid_input` 或 `error`。检查各服务商的单独结果，以了解覆盖范围、警告和后续页信息。部分结果仍可能包含科学证据。

读取 `ep://capabilities`，查看候选体数据源、本地快照可用性和可选实时访问状态。在同一连接中读取返回的 `details.uri` 所指向的详细 JSON。`result.report_sha256` 和 `result.dossier_sha256` 分别针对报告和档案资源的确切字节计算。结果存储最多保留 16 条结果，总计不超过 16 MiB，单条结果不超过 8 MiB。结果在被逐出或连接关闭时过期。[科学工作流](scientific_workflow-cn.md)
