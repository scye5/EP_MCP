# 配置

## AllWISE 颜色与对应体

在线调用 `vet_ep_candidate` 时，`allwise_radius_arcsec` 指每个 Gaia、SIMBAD、NED 位置附近的红外检索半径，默认 3″，可设为大于 0 且不超过 30″。这是项目检索窗口，不代表置信区间。完整档案的 `infrared.sources` 给出颜色、误差和质量问题，`allwise.records` 保留原始行。通过 `assess_agn` 和 `assess_stellar_flare` 可读取 `hypothesis.infrared_matches`。同一红外源可出现在多个组，`ambiguous` 标明多重关联，`wise_designation` 提醒可能重复收录。自行、历元差及搜索圈边缘均会影响关联。详见[科学评估与文献判据](ASSESSMENT.md)。

## 日常查证与缓存（2026-12-18 路由决策）

`vet_ep_candidate` 在档案模式为 live 且目标可定位时，用相同的搜索圈并行查询 AllWISE。摘要中的 allwise_count、allwise_route、allwise_status 表示源数、路径与完整性。不可用时数量为 null。完整记录在 dossier.allwise 中。红外源是补充证据，不加入关联排名或自动 AGN 分类。NADC 缺少完整性声明时标为 partial，失败或空表时转 IRSA。

ROSAT 2RXS 优先读取 NADC 计数率，再由 VizieR 提供能量流量。按源名、计数率和误差核对，冲突时采用原生记录并给出警告。匹配时使用原生 FK5 J2000 转换后的 ICRS 位置，保留 NADC 原始行及两份来源。只有 NADC 结果时按 ICRS 假设保留位置，标记 partial。计数率不会转换成流量。设置 `EP_NADC_FIRST=false` 可直接访问原生档案。

每个 stdio 服务实例为在线档案操作和 AllWISE 维护独立内存缓存。相同操作和完全相同参数的并发请求只发一次。默认有效期 300 秒，设置 `EP_ARCHIVE_CACHE_SECONDS=0` 可关闭已完成结果的复用，仍合并并发请求。允许范围为 0–3600 秒。每个缓存最多 32 项，按序列化内容计至多 4 MB。完整档案结果及通过校验的非空 AllWISE 摘要可复用，保留原始检索时间和完整性标记。不缓存服务故障、EP 凭证或候选体档案。重启服务会清空缓存。

## 公开档案快速查询

`--archive-mode live` 下可调用 `search_archive_evidence`。默认先查询 [NADC MCP](https://nadc.china-vo.org/ai/mcp)，会发送公开查询所需的坐标、适用的搜索半径和时间窗。设置 `EP_NADC_FIRST=false` 后重启可直接使用回退路径。档案模式为 offline 时该工具返回 unavailable。

```json
{
  "dataset": "allwise",
  "position": {"ra_deg": 83.633, "dec_deg": 22.0145, "frame": "ICRS"},
  "radius_arcsec": 30
}
```

| dataset | NADC 工具 | 直接查询及限制 |
|---|---|---|
| rosat_2rxs | query_historical_xray_evidence | 原生 2RXS。NADC 仅返回计数率，需要能量流量时用 search_xray_counterparts |
| hiligt | hilight_upperlimit | 不传半径。NADC 按 0.01 度缓存 24 小时，仅列出含小于号的流量线索，不能直接作定量上限。回退使用原生多任务点查询，须区分探测与上限 |
| alerts | alert_search | 额外必填 window，包含带时区的 start 和 end。按中心坐标筛选，假定无时区时间为 UTC。回退仅返回 GCN 时间窗首页，可用 search_gcn_context 续查，不包含 ATel 或空间匹配保证 |
| allwise | query_allwise | [IRSA TAP](https://irsa.ipac.caltech.edu/docs/program_interface/TAP.html) 的 allwise_p3as_psd，最多 500 行。保留 ph_qual、cc_flags，不自动判定 AGN |

检查 `route`、`status` 和 `warnings`。空结果、异常、超时和已知截断会触发直连。可用但完备性未知的摘要标为 partial。NADC 和 IRSA 的 records 是结果行，native 的 records 是原有档案响应，具体条目在各自的 items 中。坐标比较采用 ICRS 假设。正式上限仍用 get_historical_xray_constraints。

路由决策（2026-12-18）采用独立查询入口，保留原有完整查证的流量、置信度和检索范围。可通过 `uv run python benchmarks/compare_nadc.py --live --rounds 3` 显式发起配对测试。每行输出一组 JSON。两条路径独立计时，NADC 失败不会计作直连成功。

使用 `--archive-mode live` 时，SIMBAD 和 NED 锥形搜索默认先把坐标、半径和星表名发送到 [NADC MCP](https://nadc.china-vo.org/ai/mcp)。如坐标不宜发送到 NADC，请在启动环境设置 `EP_NADC_FIRST=false` 并重启，以保留原有直连方式。档案模式为 offline 时不访问 NADC。候选体模式 `--ep-mode offline` 本身不会关闭在线档案查询。

设置 `EP_NADC_PUBLIC_DNS=true` 可在服务进程中通过 `dig`（须在 PATH 中可用）查询配置的 DNS 解析器。每个 NADC MCP 会话解析公网 IPv4 地址，保留原 HTTPS 域名、SNI 和证书验证。此选项只对 NADC 请求启用直连 HTTPS，无需修改系统 DNS 或 hosts 文件。默认使用操作系统解析方式。

查询 `alerts` 时可明确指定 `alert_from` 为 `atel` 或 `gcn_circular`，同时提供带时区的有限时间窗。ATel 选择器只返回 NADC 的 ATel 条目，成功空表仅描述查询范围，档案完整性未知。ATel 查询失败时返回 unavailable。

使用经授权的 HTTPS 反向代理时，可设置 `EP_HTTP_TRUSTED_PROXY_ORIGINS=https://science.china-vo.org`，或启动时指定 `--http-trusted-proxy-origin https://science.china-vo.org`。环境变量支持逗号分隔的多个来源，命令行参数可重复。每个精确的 HTTPS 来源同时配置对应的 Host 和 Origin 校验。服务仍监听本地回环地址，未配置时仍仅允许本地来源。HTTPS 与客户端认证由网关负责。

在私有 Streamable HTTP 服务中读取获授权的真实 EP 已处理导出，可设置 `--http-allow-real-offline-export --ep-mode offline --offline-record-path PATH --archive-mode live`。服务进程须提供随机生成的至少 32 字符 URL 安全令牌 `EP_HTTP_ACCESS_TOKEN`。所有 HTTP 请求均须携带匹配的 `X-EP-MCP-Access-Token` 请求头，包括初始化、工具及资源读取。客户端通过进程环境变量提供令牌，避免写入仓库。覆盖和产品模式可查询公开在线接口，EP 观测访问保持离线。此模式无需 TDIC 凭证，需确保导出和坐标查询获授权并使用合法 HTTPS 路由。

### HTTP 公共与私有服务

只使用公开科学档案时，启动 `ep-mcp --transport streamable-http --http-public-archives`。默认选择 offline EP 空候选体快照、live 公共档案、公开覆盖、公开产品清单及公开 WXT 版本导航。调用方可直接传入天体坐标或获授权的规范化观测。该服务不接收本地候选体导出或 TDIC 凭据；受保护的候选体查找返回不可用或空结果。

本人授权的 TDIC 实时服务可使用 `ep-mcp --transport streamable-http --http-allow-live-ep --ep-mode live --archive-mode live`，并按下方配置查询窗口。启动前须分别注入 `EP_HTTP_ACCESS_TOKEN` 和 `EP_TDIC_TOKEN`。每个 MCP 会话独立初始化同一服务拥有者授权的 TDIC provider 和结果存储。仅限经拥有者授权使用该 TDIC 数据的客户端，公开托管服务应使用公共档案配置。私有 HTTP 接受标准 `Authorization: Bearer <EP_HTTP_ACCESS_TOKEN>` 或原 `X-EP-MCP-Access-Token` 请求头。SCOW 临时代理仍需要平台会话认证；由 NADC 管理的公共 HTTPS 路由才可提供无需 SCOW Cookie 的 URL 接入。

## 星表路由决策记录（2026-12-18）

采用 `query_counterpart_candidates` 分别请求 simbad 和 ned。相比单表工具，它返回每个星表的完整性、条数和截断标志。仅接受完整、非空且通过范围和字段检查的结果。空表交由原生接口复核。超时、异常、截断或超过本地行数限制也会回退，在 warnings 中记录原因类别。NADC 最多使用档案超时的三分之一，上限 15 秒。endpoint 和 evidence 标识实际来源。

请求坐标转换为 ICRS 度，半径使用角秒。按项目假设将返回坐标解释为 ICRS，并在结果中标记。保留原始行，不推断红移参考系。Gaia DR3 仍直连以保留参考历元、自行和距离信息。名称解析、历史流量上限、告警及科学评估沿用原有实现。

受信任的本地 MCP 客户端会启动一个专用 stdio 进程。命令行标志优先于对应的环境设置。启动器直接向进程提供环境设置。公开档案查询需要网络连接。

候选体模式默认为 `offline`。Docker 和 HTTP 默认使用 `live` 外部档案，本地 stdio 默认使用 `offline` 档案。未挂载真实导出时不提供本地候选体。公开查询可能将坐标、名称和时间窗发送到外部服务。无网络授权时请使用 `--archive-mode offline`。通过 [会话工具](private-https.md) 查看和切换当前模式。

只有在联合处理并向公共存档传输数据已获授权时，才添加 `--archive-mode live --archive-timeout 30 --archive-concurrency 8`。为确保运行可复现，请记录运行模式、导出文件修订版和检索日期、本地策略版本、参数及结果摘要。

## EP 公开观测覆盖

使用 `uv run --frozen ep-mcp --ep-coverage-mode live` 启用 `check_ep_coverage` 的 EP 匿名 JSON API 查询。该选项独立于候选体访问模式。覆盖数据源默认沿用归档模式。使用 `--ep-coverage-mode offline --ep-coverage-export-path PATH` 回放本地查询结果。导出文件保存原始查询、结果页、采集时间与合成数据标记。 · [工具和结果说明](tools_reference-cn.md)

## EP 公开产品清单

使用 `uv run --frozen ep-mcp --ep-product-mode live` 启用匿名清单查询，适用于独立工具和测量验证中的可选 `product_manifest`。产品模式默认沿用归档模式。使用 `--ep-product-mode offline --ep-product-export-path PATH` 回放本地采集的公开清单页。

## FXT 搜索和 WXT 观测版本

使用 `--ep-observation-mode live` 启用 FXT 搜索和 WXT 版本导航。FXT 按位置或源 ID 查询需要本地注入具备 API 资格的 TDIC 凭据（stdio 使用 `ep-mcp login` 和 `--tdic-session`），且具有 `FXT_ACCESS` 或 `FXT_VIEW` 权限。WXT 版本导航使用匿名访问。按位置和时间查询 FXT 公开覆盖时，使用 `--ep-coverage-mode live`。离线回放使用 `--ep-observation-export-path PATH`。

## 获授权的 WXT 候选体查询

使用 `--ep-candidate-discovery-live` 启用 `list_ep_transient_candidates`，并在本地配置具有 API 资格且具备 `WXT_ACCESS` 或 `TA_TOOLS` 权限的 TDIC 凭据（stdio 使用 `ep-mcp login` 和 `--tdic-session`）。查询的时间窗口由工具参数提供。使用 `--ep-mode live` 时也可使用该工具。 [凭据配置](../SECURITY-cn.md)

## 设置项

| 标志 | 环境变量 | 默认值或适用范围 |
| --- | --- | --- |
| `--ep-mode` | `EP_PROVIDER_MODE` | `offline` |
| `--archive-mode` | `EP_ARCHIVE_MODE` | Docker/HTTP `live`, stdio `offline` |
| `--ep-coverage-mode` | `EP_COVERAGE_MODE` | 默认沿用归档模式，独立于候选体访问 |
| `--ep-coverage-export-path` | `EP_COVERAGE_EXPORT_PATH` | 可选的离线覆盖 JSON 导出文件 |
| `--ep-product-mode` | `EP_PRODUCT_MODE` | 默认沿用归档模式，独立于候选体访问 |
| `--ep-product-export-path` | `EP_PRODUCT_EXPORT_PATH` | 可选的离线公开产品清单 JSON 导出文件 |
| `--ep-observation-mode` | `EP_OBSERVATION_MODE` | 默认沿用 EP 模式，控制 FXT 搜索和 WXT 版本导航 |
| `--ep-observation-export-path` | `EP_OBSERVATION_EXPORT_PATH` | 可选的离线观测查询 JSON 导出文件 |
| `--ep-candidate-discovery-live` | | 启用无需启动快照的获授权 WXT 候选体查询 |
| `--offline-record-path` | `EP_OFFLINE_RECORD_PATH` | 离线 EP 模式下必填；实时 EP 模式下可选的回退数据 |
| `--archive-timeout` | `EP_ARCHIVE_TIMEOUT` | 每次存档操作 30 秒，包含排队时间；上限 120 秒 |
| `--archive-concurrency` | `EP_ARCHIVE_CONCURRENCY` | 每个进程最多并行执行 8 次存档操作；允许范围为 1–32 |
| `--scientific-defaults` |  | 随附的带版本元数据策略。仅在获授权时使用本地 YAML 策略 |
| `--ep-start-time`、`--ep-end-time` | `EP_LIVE_START_TIME`、`EP_LIVE_END_TIME` | 实时 EP 模式下必填 |
| `--ep-ra`、`--ep-dec`、`--ep-radius-deg` |  | 可选的实时锥形查询，需同时提供，单位为 FK5 J2000 度 |
| `--ep-timeout` | `EP_LIVE_TIMEOUT` | 每次 TDIC 请求 25 秒，包含允许的重试；上限 120 秒 |

实时查询窗口使用带时区的 ISO 8601 整秒时间戳，跨度最多三天。TDIC 会严格筛选位于边界时间之间的观测，并为每次观测和 CMOS 选择最新版本。在终端运行 `ep-mcp login`，按提示输入邮箱和 API 密码。使用明确获授权的时间窗口，通过 `ep-mcp --tdic-session --ep-mode live --archive-mode offline` 启动服务。通过 `ep://capabilities` 查看实际生效的访问状态；更改时间窗口或凭据时，请重启专用进程。[安全和访问](../SECURITY-cn.md)

### 公开 WXT Notices 快照

将 GCN Kafka 的 `gcn.notices.einstein_probe.wxt.alert` 主题消息正文保留为
JSONL，每行一条原始 Notice。用 `--ep-wxt-notices-path /path/wxt.jsonl`
或 `EP_WXT_NOTICES_PATH` 指定服务端文件。Docker 部署时可将文件只读挂载，
并使用容器内路径。工具调用无需 TDIC，`--ep-alerts-live` 仅控制另一个工具的公开通报查询。

`search_ep_alerts` 可以组合 `window`（含端点的触发时刻）、
`cone`（告警报告位置与锥中心的球面距离）和 `significance`（下限包含等值）。
显著性指定 `metric: image_snr` 或 `metric: rate_snr`、`minimum`、
GCN 字段定义 `definition`，以及可选的 `unit: dimensionless`。
缺少筛选所需位置或 SNR 的记录会报告为部分结果。

每次调用读取一次快照。支持 schema v4.1.0、v7.3.0 和 v7.4.0，上限 1 MiB
和 1,000 行。保留单条 Notice 的原始字段、事件 ID、修订和来源指纹。
结果的时间覆盖取决于采集范围。文件缺失或无法读取返回 `unavailable`。

已有触发号时，可用 [Astro-COLIBRI 原始通报接口](https://www.astro-colibri.science/apidoc)
下载可用的 Notice，并将每个 JSON 对象写成一行。例如
[WXT 触发 01709251028](https://astro-colibri.science/voevent?trigger_id=01709251028)
返回 GCN WXT v4.1.0 消息。保留返回的 `$schema`、触发号和原始字段，并随快照记录获取 URL。
该接口按已知触发号取单条通报，快照覆盖范围由实际取得的记录决定。
[NASA GCN Einstein Probe](https://gcn.nasa.gov/missions/einstein-probe)
