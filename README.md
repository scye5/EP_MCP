#  EP MCP

***研启计划项目***


```mermaid
flowchart TB
    client["MCP 客户端"]
    subgraph server["ep-mcp · 本地只读服务"]
        api["MCP 工具与资源"]
        science["候选体核查 <br/>测量验证 · 对应源匹配 · 历史约束 · 假设评估"]
        ep["EP 候选体适配器"]
        archives["档案适配器"]
        api --> science
        science --> ep
        science --> archives
    end
    client <-->|stdio| api
    ep --> snapshots["合成样例 · 本地 JSON · 获授权的 TDIC 快照"]
    archives --> modes["合成回放 · 离线不可用 · 在线查询"]
    modes -->|live| sources["SIMBAD · NED · Gaia · ROSAT · eROSITA · HiLIGT · GCN"]
```


EP MCP 是一个只读的本地[模型上下文协议（Model Context Protocol）](https://modelcontextprotocol.io/)服务器，用于核查爱因斯坦探针已处理的候选体。它整理爱因斯坦探针元数据、识别候选体对应源、收集历史 X 射线和 GCN 上下文，并生成包含溯源、覆盖范围和科学不确定性的档案。此公开测试版本为 `v0.1.0-beta.1`（Python 包元数据中的版本为 `0.1.0b1`）。

## 运行合成示例

使用EP MCP，请参考[安装与使用](INSTALLATION-cn.md)文档。

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，并在已获授权的检出目录中打开终端。请使用 CPython 3.11 或更高版本。

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

配置本地 MCP 客户端，通过 stdio 启动已安装的 `ep-mcp` 可执行文件。[安装指南](INSTALLATION-cn.md)包含客户端配置和 MCP Inspector 操作示例。随附的 fixture 模式使用合成爱因斯坦探针数据和存档数据，无需网络访问或爱因斯坦探针凭据即可运行。

1. 使用 `{"limit":2}` 调用 `list_ep_candidates`。
2. 使用 `{"candidate_id":"SIM-001"}` 调用 `validate_ep_measurements`。在返回的 `details.uri` 中读取报告。
3. 使用相同的 ID 调用 `vet_ep_candidate`，并在同一连接中读取档案资源。

## 使用您自己的数据

可通过 `--ep-mode offline --offline-record-path /absolute/path/export.json` 传入您有权使用的已处理导出数据。离线存档模式会断开外部服务连接。只有在明确选择 `--archive-mode live` 时才会查询公共存档。这些请求可能会向服务商披露位置、名称或时间窗口。可选的 TDIC 快照采用单独的授权门控机制，并通过本地注入的授权凭据使用。[配置和运行模式](docs/configuration-cn.md) · [安全和访问](SECURITY-cn.md)

快速查看参考支持目视复核。数值结论取决于兼容且具备出处说明的测量数据和覆盖范围。该工作流保留未知的流量统计量、吸收约定、包含区域和持续时间。候选替代解释和假设评估仍属于暂定结论。[科学工作流](docs/scientific_workflow-cn.md) · [局限性](docs/limitations-cn.md)

## 文档

- [测试版验证报告](docs/release-audit-cn.md)
- [安装与使用](INSTALLATION-cn.md)
- [工具和资源参考](docs/tools_reference-cn.md)
- [数据源和溯源](docs/data_sources-cn.md)
- [故障排查](docs/troubleshooting-cn.md)

---

---


EP MCP is a read-only, local [Model Context Protocol](https://modelcontextprotocol.io/) server for vetting processed Einstein Probe candidates. It organizes EP metadata, identifies candidate counterparts, collects historical X-ray and GCN context, and produces a dossier with provenance, coverage, and scientific uncertainties. The proposed public beta is `v0.1.0-beta.1` (`0.1.0b1` in Python package metadata).

```mermaid
flowchart TB
    client["MCP Client"]
    subgraph server["ep-mcp · Local read-only server"]
        api["MCP Tools and resources"]
        science["Candidate vetting<br/>Measurement Validation · Counterpart Match · Historical Constraints · Hypothesis Assessment"]
        ep["EP provider"]
        archives["Archive providers"]
        api --> science
        science --> ep
        science --> archives
    end
    client <-->|stdio| api
    ep --> snapshots["Synthetic Examples · Local JSON · Authorized TDIC Snapshots"]
    archives --> modes["Synthetic Replay · Offline Unavailable · Online Query"]
    modes -->|live| sources["SIMBAD · NED · Gaia · ROSAT · eROSITA · HiLIGT · GCN"]
```




## Run the synthetic example

Please check [Installation and usage](INSTALLATION.md).

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and open a terminal in an authorized checkout. Use CPython 3.11 or newer.

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

Configure a local MCP client to launch the installed `ep-mcp` executable over stdio. The [installation guide](INSTALLATION.md) includes a client configuration and an MCP Inspector walkthrough. The bundled fixture mode uses synthetic EP and archive data. It runs without network access or EP credentials.

1. Call `list_ep_candidates` with `{"limit":2}`.
2. Call `validate_ep_measurements` with `{"candidate_id":"SIM-001"}`. Read the report at the returned `details.uri`.
3. Call `vet_ep_candidate` with the same ID and read the dossier resource in the same connection.

## Use your own data

Pass a processed export you are authorized to use with `--ep-mode offline --offline-record-path /absolute/path/export.json`. Offline archive mode disconnects external services. Choose `--archive-mode live` explicitly to query public archives. Those requests can disclose a position, name or time window to the provider. An optional, separately gated TDIC snapshot is available with an authorized locally injected credential. [Configuration and modes](docs/configuration.md) · [Security and access](SECURITY.md)

Quick-look references support visual review. Numerical conclusions depend on compatible, attributed measurements and coverage. The workflow preserves unknown flux statistics, absorption conventions, containment and duration. Candidate alternatives and hypothesis assessments remain provisional. [Scientific workflow](docs/scientific_workflow.md) · [Limitations](docs/limitations.md)

## Documentation

- [Beta verification report](docs/release-audit.md)
- [Install and connect a client](INSTALLATION.md)
- [Tool and resource reference](docs/tools_reference.md)
- [Data sources and provenance](docs/data_sources.md)
- [Troubleshooting](docs/troubleshooting.md)
