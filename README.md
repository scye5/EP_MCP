#  EP MCP

***研启计划项目***

[HTTPS 部署与个人授权](docs/private-https.md) · 会话工具 `get_runtime_config`、`set_runtime_config`、`reset_runtime_config`


```mermaid
flowchart TB
    client["MCP 客户端"]
    subgraph server["ep-mcp · 只读服务"]
        api["MCP 工具与资源"]
        science["候选体核查 <br/>测量验证 · 对应源匹配 · 历史约束 · 假设评估"]
        ep["EP 候选体适配器"]
        archives["档案适配器"]
        api --> science
        science --> ep
        science --> archives
    end
    client <-->|stdio / HTTPS| api
    ep --> snapshots["本地 JSON · 获授权的 TDIC 快照"]
    archives --> modes["离线不可用 · 在线查询"]
    modes -->|live| sources["SIMBAD · NED · Gaia · ROSAT · eROSITA · HiLIGT · GCN"]
```


EP MCP 是一个只读的[模型上下文协议（Model Context Protocol）](https://modelcontextprotocol.io/)服务器，用于核查爱因斯坦探针已处理的候选体。它整理爱因斯坦探针元数据、识别候选体对应源、收集历史 X 射线和 GCN 上下文，并生成包含溯源、覆盖范围和科学不确定性的档案。此公开测试版本为 `v0.1.0-beta.2`（Python 包元数据中的版本为 `0.1.0b2`）。

## 运行真实候选体示例

使用EP MCP，请参考[安装与使用](INSTALLATION-cn.md)文档。

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，并在已获授权的检出目录中打开终端。请使用 CPython 3.11 或更高版本。

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

按照安装指南通过 stdio 启动 `ep-mcp`，使用 `--ep-mode offline --archive-mode live` 读取五源快照并查询公共档案。查看具体配置和工具结果。[安装指南](INSTALLATION-cn.md) · [示例快照](docs/examples/candidates.json)

1. 使用 `{"limit":2}` 调用 `list_ep_candidates`。
2. 使用 `{"candidate_id":"3181374"}` 调用 `validate_ep_measurements`，从 `details.uri` 读取 HD 14784 的测量报告。
3. 使用 `{"candidate_id":"3181374","gcn":{"name":"HD 14784","literal_name":true}}` 调用 `vet_ep_candidate`，在同一连接中读取详细档案。也可以直接保存完整 JSON。[保存与阅读查证档案](INSTALLATION-cn.md#保存并阅读完整查证档案)

## 使用您自己的数据

可通过 `--ep-mode offline --offline-record-path /absolute/path/export.json` 传入您有权使用的已处理导出数据。离线存档模式会断开外部服务连接。只有在明确选择 `--archive-mode live` 时才会查询公共存档。这些请求可能会向服务商披露位置、名称或时间窗口。可选的 TDIC 快照采用单独的授权门控机制，并通过本地注入的授权凭据使用。[配置和运行模式](docs/configuration-cn.md) · [安全和访问](SECURITY-cn.md)

快速查看参考支持目视复核。数值结论取决于兼容且具备出处说明的测量数据和覆盖范围。该工作流保留未知的流量统计量、吸收约定、包含区域和持续时间。候选替代解释和假设评估仍属于暂定结论。[科学工作流](docs/scientific_workflow-cn.md) · [局限性](docs/limitations-cn.md)

## 文档

- [测试版验证报告](docs/release-audit-cn.md)
- [安装与使用](INSTALLATION-cn.md)
- [工具和资源参考](docs/tools_reference-cn.md)
- [数据源和溯源](docs/data_sources-cn.md)
- [Demo B：协同观测信息包](docs/demo_b-cn.md)
- [Demo C：XRB/CV 候选筛选](docs/demo_c-cn.md)
- [Demo C 预注册评测协议](docs/demo_c-preregistration-cn.md)
- [网页与 HTTP MCP 入口](docs/web-entry-cn.md)
- [任务级测试集与四项指标](docs/task_set-cn.md)
- [故障排查](docs/troubleshooting-cn.md)

---

---


EP MCP is a read-only [Model Context Protocol](https://modelcontextprotocol.io/) server for vetting processed Einstein Probe candidates. It organizes EP metadata, identifies candidate counterparts, collects historical X-ray and GCN context, and produces a dossier with provenance, coverage, and scientific uncertainties. The proposed public beta is `v0.1.0-beta.2` (`0.1.0b2` in Python package metadata).

```mermaid
flowchart TB
    client["MCP Client"]
    subgraph server["ep-mcp · Read-only server"]
        api["MCP Tools and resources"]
        science["Candidate vetting<br/>Measurement Validation · Counterpart Match · Historical Constraints · Hypothesis Assessment"]
        ep["EP provider"]
        archives["Archive providers"]
        api --> science
        science --> ep
        science --> archives
    end
    client <-->|stdio / HTTPS| api
    ep --> snapshots["Local JSON · Authorized TDIC Snapshots"]
    archives --> modes["Offline Unavailable · Online Query"]
    modes -->|live| sources["SIMBAD · NED · Gaia · ROSAT · eROSITA · HiLIGT · GCN"]
```




## Run the real-candidate example

Please check [Installation and usage](INSTALLATION.md).

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and open a terminal in an authorized checkout. Use CPython 3.11 or newer.

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

Follow the installation guide to launch `ep-mcp` over stdio with `--ep-mode offline --archive-mode live`. The server loads the five-candidate snapshot and queries public archives. [Installation guide](INSTALLATION.md) · [Example snapshot](docs/examples/candidates.json)

1. Call `list_ep_candidates` with `{"limit":2}`.
2. Call `validate_ep_measurements` with `{"candidate_id":"3181374"}` and read the HD 14784 measurement report at `details.uri`.
3. Call `vet_ep_candidate` with `{"candidate_id":"3181374","gcn":{"name":"HD 14784","literal_name":true}}` and read the dossier in the same connection. The example client can save the full JSON. [Save and read the full dossier](INSTALLATION.md#save-and-read-the-full-dossier)

## Use your own data

Pass a processed export you are authorized to use with `--ep-mode offline --offline-record-path /absolute/path/export.json`. Offline archive mode disconnects external services. Choose `--archive-mode live` explicitly to query public archives. Those requests can disclose a position, name or time window to the provider. An optional, separately gated TDIC snapshot is available with an authorized locally injected credential. [Configuration and modes](docs/configuration.md) · [Security and access](SECURITY.md)

Quick-look references support visual review. Numerical conclusions depend on compatible, attributed measurements and coverage. The workflow preserves unknown flux statistics, absorption conventions, containment and duration. Candidate alternatives and hypothesis assessments remain provisional. [Scientific workflow](docs/scientific_workflow.md) · [Limitations](docs/limitations.md)

## Documentation

- [Beta verification report](docs/release-audit.md)
- [Install and connect a client](INSTALLATION.md)
- [Tool and resource reference](docs/tools_reference.md)
- [Data sources and provenance](docs/data_sources.md)
- [Demo B source context package (Chinese)](docs/demo_b-cn.md)
- [Demo C XRB/CV screening (Chinese)](docs/demo_c-cn.md)
- [Task set and metrics (Chinese)](docs/task_set-cn.md)
- [Troubleshooting](docs/troubleshooting.md)
