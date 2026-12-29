# EP MCP

**研启计划项目** · [English](#english)

EP MCP 为 MCP 客户端提供只读的爱因斯坦探针（Einstein Probe）数据查询与候选体核查服务。你可以查 WXT 和 FXT 观测及产品，核对候选体测量，比较可能的对应源，并追溯历史 X 射线观测和相关通报。

## 连接服务

按[接入与个人授权指南](docs/private-https.md)添加 Streamable HTTP 服务。公开查询无需 TDIC 账号。访问受限数据时，在客户端发起 OAuth 登录，或按指南配置个人 Bearer 密钥。请勿在对话或工具参数中填写凭据。

本地运行可通过 stdio 读取[示例快照](docs/examples/candidates.json)或获授权的导出文件。详见[安装与使用](INSTALLATION-cn.md)。

## 系统架构

```mermaid
flowchart TB
    remote["远程 MCP 客户端"] -->|"HTTPS · Streamable HTTP"| gateway["共享服务入口<br/>公开访问或个人授权"]
    localClient["本地 MCP 客户端"] -->|"stdio"| processNode["本地专用进程"]

    subgraph core["EP MCP · 只读服务"]
        session["会话管理<br/>权限、运行模式与快照"]
        tools["MCP 工具与资源<br/>参数校验与调用分发"]
        store[("会话结果存储<br/>报告与分页资源")]
        science["科学服务<br/>测量验证、对应源匹配、历史约束与假设评估"]
        ep["EP 数据适配器"]
        archive["外部档案适配器"]
        session --> tools
        tools <-->|"保存与读取"| store
        tools --> science
        tools -->|"观测与产品查询"| ep
        science --> ep
        science --> archive
    end

    gateway --> session
    processNode --> session
    ep --> exports["获授权的本地导出"]
    ep --> providers["TDIC · EP OpenAPI<br/>ESA EPSA"]
    archive --> catalogs["星表与通报<br/>SIMBAD · NED · Gaia<br/>AllWISE · GCN · ATel"]
    archive --> xray["X 射线档案<br/>HiLIGT · ROSAT · eROSITA"]

    classDef main fill:#17365d,stroke:#17365d,color:#fff
    classDef adapter fill:#e8f5f2,stroke:#398477,color:#123e38
    classDef resource fill:#f4f1fa,stroke:#8872ad,color:#42335e
    class session,tools,science main
    class ep,archive adapter
    class store,exports,providers,catalogs,xray resource
```

远程服务与本地进程共用同一套核心组件。EP 数据和外部档案可分别配置访问模式，例如读取本地候选体快照，同时在线查询公开星表。[实现说明](IMPLEMENTATION.md)


## 候选体核查流程

```mermaid
flowchart TD
    client(["MCP 客户端"]) --> vet["vet_ep_candidate<br/>候选体 ID、标准化观测或天球坐标"]
    vet --> target["解析目标，检查坐标与搜索半径"]
    target --> cat["对应源匹配<br/>SIMBAD · NED · Gaia"]
    target --> xray["历史 X 射线探测与上限<br/>HiLIGT · ROSAT · eROSITA"]
    target --> gcn["事件与后随观测<br/>GCN 通报"]
    target -. 在线补充 .-> ir["红外测光<br/>AllWISE"]
    cat --> review["综合证据，评估恒星耀发与 AGN 假设"]
    xray --> review
    gcn --> review
    ir --> review
    review --> report["核查报告<br/>候选对应源、证据来源、不确定性与缺项"]
    tdic["已授权的 TDIC 记录<br/>WXT · TA · FXT"] -. 按需补充 .-> report
    report --> read(["同一会话读取详情并人工复核"])

    classDef main fill:#17365d,stroke:#17365d,color:#fff
    classDef evidence fill:#e8f5f2,stroke:#398477,color:#123e38
    classDef extra fill:#f4f1fa,stroke:#8872ad,color:#42335e
    class vet,review,report main
    class cat,xray,gcn evidence
    class ir,tdic extra
```

各档案查询并行执行。若坐标或搜索半径不可用，服务会跳过空间查询，仍尝试检索 GCN 通报。需要逐项核对测量时，可单独调用 `validate_ep_measurements`。


## 从一个问题开始

| 想了解什么 | 可直接发给客户端的请求 |
| --- | --- |
| 公开观测与产品 | 查询 EP241101a 的公开产品，列出 ObsID、仪器、探测器和可用版本。 |
| 候选体核查 | 在示例快照中核查候选体 3181374，列出测量缺项、可能的对应源、历史 X 射线约束和 GCN 通报。 |
| TDIC 观测历史 | 查看当前账号的权限，按指定时间窗查找 WXT 候选体，并对照 TA 复核记录和 FXT 测量。 |

先用 `tools/list` 查看当前会话可用的工具。收到 `partial` 时，检查 `warnings` 和各数据源的查询状态。完整报告可在同一会话中通过 `details.uri` 读取。

观测覆盖只能说明位置落在视场内。判断未探测、流量上限或源的性质，还需核对灵敏度、能段和对应源的不确定性。在线查询可能向外部档案发送坐标、名称或时间范围。

## 文档

- [工具与资源](docs/tools_reference-cn.md) · [运行配置](docs/configuration-cn.md) · [故障排查](docs/troubleshooting-cn.md) · [安全与访问](SECURITY-cn.md)
- [科学工作流](docs/scientific_workflow-cn.md) · [数据来源](docs/data_sources-cn.md) · [局限性](docs/limitations-cn.md)
- [协同观测信息包](docs/demo_b-cn.md) · [XRB/CV 候选筛选](docs/demo_c-cn.md) · [任务评测](docs/task_set-cn.md)

## English

EP MCP is a read-only [Model Context Protocol](https://modelcontextprotocol.io/) server for Einstein Probe observations and processed candidates. It connects WXT and FXT records with catalogue matches, historical X-ray constraints and published reports.

Follow the [HTTPS access guide](docs/private-https.md) to connect a Streamable HTTP client. Public queries need no TDIC account. For restricted data, use OAuth or a personal Bearer key. Keep credentials out of prompts and tool arguments. For local stdio with an authorized export, see [Installation](INSTALLATION.md).

Start with `tools/list`. Try asking for public products for EP241101a, or vet candidate `3181374` in the example snapshot. Inspect `warnings` and provider outcomes for incomplete queries. Read `details.uri` in the same session for the full report. Live archives may receive coordinates, names and time windows.

[Tools](docs/tools_reference.md) · [Configuration](docs/configuration.md) · [Troubleshooting](docs/troubleshooting.md) · [Security](SECURITY.md) · [Workflow](docs/scientific_workflow.md) · [Sources](docs/data_sources.md) · [Limitations](docs/limitations.md) · [Contributing](CONTRIBUTING.md)
