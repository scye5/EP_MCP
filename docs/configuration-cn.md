# 配置

受信任的本地 MCP 客户端会启动一个专用 stdio 进程。命令行标志优先于对应的环境设置。启动器直接向进程提供环境设置。默认配置无需账户、网络连接或配置文件。

| EP 模式 | 候选体数据源 | 默认存档模式 |
| --- | --- | --- |
| `fixture` | 随附的合成案例 | `fixture` |
| `offline` | 已处理的 JSON 导出数据 | `offline` |
| `live` | 一个获授权的 TDIC 快照，可选离线回退 | `offline` |

存档 `fixture` 模式会重放合成证据。存档 `offline` 模式会将断开连接的服务商报告为不可用。存档 `live` 模式可在 EP 使用 `offline` 或 `live` 模式时启用真实的公共存档查询。实时存档请求可能会向第三方发送候选体坐标、名称和查询时间窗口。请使用受信任且获准处理相应数据的导出文件和客户端。[数据源](data_sources-cn.md) · [安全和访问](../SECURITY-cn.md)

## 无凭据示例

请在检出目录中运行以下命令。若要使用第二条命令处理真实数据，请将随附的合成示例路径替换为结构相同且获授权的导出文件。

```sh
uv run --frozen ep-mcp --ep-mode fixture --archive-mode fixture
uv run --frozen ep-mcp --ep-mode offline --archive-mode offline \
  --offline-record-path "$PWD/src/ep_mcp/adapters/data/synthetic_export.json"
```

归档模式 `offline` 禁用归档查询，返回 `unavailable`。本地 EP 导出配合合成归档回放时，请使用 `--ep-mode offline --archive-mode fixture`。只有 `--archive-mode live` 启用真实归档客户端。

只有在联合处理并向公共存档传输数据已获授权时，才添加 `--archive-mode live --archive-timeout 30 --archive-concurrency 8`。为确保运行可复现，请记录运行模式、导出文件修订版和检索日期、本地策略版本、参数及结果摘要。

## EP 公开观测覆盖

使用 `uv run --frozen ep-mcp --ep-coverage-mode live` 启用 `check_ep_coverage` 的 EP 匿名 JSON API 查询。该选项独立于候选体访问模式。覆盖数据源默认沿用归档模式。使用 `--ep-coverage-mode offline --ep-coverage-export-path PATH` 回放本地查询结果。导出文件保存原始查询、结果页、采集时间与合成数据标记。 [合成导出示例](../src/ep_mcp/adapters/data/synthetic_coverage.json) · [工具和结果说明](tools_reference-cn.md)

## EP 公开产品清单

使用 `uv run --frozen ep-mcp --ep-product-mode live` 启用匿名清单查询，适用于独立工具和测量验证中的可选 `product_manifest`。产品模式默认沿用归档模式。使用 `--ep-product-mode offline --ep-product-export-path PATH` 回放本地采集的公开清单页。 [合成导出示例](../src/ep_mcp/adapters/data/synthetic_manifests.json)

## FXT 搜索和 WXT 观测版本

使用 `--ep-observation-mode live` 启用 FXT 搜索和 WXT 版本导航。FXT 按位置或源 ID 查询需要本地注入具备 API 资格的 `EP_TDIC_TOKEN`，且具有 `FXT_ACCESS` 或 `FXT_VIEW` 权限。WXT 版本导航使用匿名访问。按位置和时间查询 FXT 公开覆盖时，使用 `--ep-coverage-mode live`。离线回放使用 `--ep-observation-export-path PATH`。 [合成导出示例](../src/ep_mcp/adapters/data/synthetic_observations.json)

## 获授权的 WXT 候选体查询

使用 `--ep-candidate-discovery-live` 启用 `list_ep_transient_candidates`，并在本地配置具有 API 资格且具备 `WXT_ACCESS` 或 `TA_TOOLS` 权限的 `EP_TDIC_TOKEN`。查询的时间窗口由工具参数提供。使用 `--ep-mode live` 时也可使用该工具。 [凭据配置](../SECURITY-cn.md)

## 设置项

| 标志 | 环境变量 | 默认值或适用范围 |
| --- | --- | --- |
| `--ep-mode` | `EP_PROVIDER_MODE` | `fixture` |
| `--archive-mode` | `EP_ARCHIVE_MODE` | EP 为 fixture 时使用 `fixture`，其他情况使用 `offline` |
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

实时查询窗口使用带时区的 ISO 8601 整秒时间戳，跨度最多三天。TDIC 会严格筛选位于边界时间之间的观测，并为每次观测和 CMOS 选择最新版本。受信任的本地启动器可以向专用进程注入 `EP_TDIC_TOKEN`，并在已知时注入 `EP_TDIC_TOKEN_EXPIRES_AT`。使用明确获授权的时间窗口，通过 `ep-mcp --ep-mode live --archive-mode offline` 启动服务。通过 `ep://capabilities` 查看实际生效的访问状态；更改时间窗口或凭据时，请重启专用进程。[安全和访问](../SECURITY-cn.md)
