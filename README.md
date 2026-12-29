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

支持 MCP OAuth 的客户端可通过[云端授权](docs/private-https.md#oauth)连接 EP MCP，无需手动写入 Token。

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

### Anonymous MCP tool discovery

The default anonymous `tools/list` response returns every tool with its input
schema and annotations. Tool calls still return structured results. To include
the complete schemas, send `"bao.ac.cn/ep-tool-output-schemas": true` in
`params._meta`. To receive four tools per page, send
`"bao.ac.cn/ep-tool-pages": true` in `params._meta`. These options can be
combined. For subsequent pages send the returned `nextCursor` as
`params.cursor`. Clients that support gzip can send `Accept-Encoding: gzip`.

### Public FXT coverage and product selectors

Use `search_ep_fxt` with `action="observations"` and a query containing
`position` (including its frame) and `window`. The EP archive checks coverage
at that point. Use `page_size` and the returned cursor to continue.
For a cone of ESA FXT product metadata, set `backend="astroquery"` and pass
`position` and `radius_arcsec` without a window.

For `get_ep_products`, start with `action="inventory"` and provide exactly one
of `query.target_name` and `query.obs_id`. Use `next_offset` to continue.
Copy `obs_id`, `instrument`, `level`, `detnam`, `version` and `product_type`
from a matching selection into a `manifest` query. The version is the archive
selection version, including any leading zeros. An ESA metadata manifest
with `backend="astroquery"` requires `obs_id` and uses inventory offsets
for pagination.

### MCP result states

| Business status | MCP `isError` | Meaning |
| --- | --- | --- |
| `ok` | false | The requested result completed within the tool's scope. |
| `empty` | false | The query completed with no matching rows in that scope. |
| `partial` | false | Some results, pages, or evidence are usable. Read `warnings` for gaps, provider failures, or continuation. |
| `unavailable` | true | The requested result could not be obtained from the selected source or access scope. |
| `invalid_input`, `error` | true | Correct the request or inspect the reported execution failure. |

Runtime access denials also set `isError`. Status and warnings are available in
`structuredContent` and the JSON text content. Provider outcomes retain their
own coverage, nondetection, and query completion metadata. An empty row set
with unknown coverage leaves the coverage unknown.

### Anonymous archive latency and fallback

Anonymous HTTPS sessions share a process-local, size-bounded cache of exact
public archive queries. EP credentials, candidate dossiers and result resources
remain session-scoped. Complete results and validated GCN continuation pages
use the configured archive cache TTL. Reusable partial results and transient
failures may be held for at most 60 seconds and retain their original status,
warnings and provenance. Set `EP_ARCHIVE_CACHE_SECONDS=0` to disable stored
results. Concurrent identical requests can still share a single upstream call.

NADC MCP is tried first for compatible catalogue operations and public AllWISE
lookups. AllWISE can fall back to IRSA and then the CDS VizieR mirror. NASA GCN
Circular keyword and submission-time searches use NASA's native archive, and
formal historical limits retain the ESA HiLIGT and eROSITA routes. The NADC
spatial alert search and unverified cached flux summaries have different scopes.

GCN detail reads can overlap while observing the archive request spacing.
Dossier pagination uses a shared time budget and keeps completed pages and
the continuation cursor. Archive deadlines include queue time, and native
eROSITA positional bounds use a short connection budget so upstream failures
do not hold otherwise usable results.

### Retrieve a complete detailed result

For large results, start with `details.transfer.first_uri` in
`resources/read` and follow `next_uri` until it is null. Each response
carries up to 64 KiB of compressed bytes in its base64 `data` field, along
with its one-based part number. Decode each part separately, concatenate
the compressed bytes in order, and decompress the zlib stream once to
recover the original UTF-8 JSON. `details.transfer` provides the number of
parts, both byte sizes, and SHA-256 digests for the compressed stream and
the recovered JSON.

Clients that can accept the complete JSON response can read `details.uri`
once. The existing `first_page_uri` text pages and `first_chunk_uri`
compressed chunks remain available. Detailed results can only be read in
the MCP session that created them and are subject to the result-store limits.

### Personal TDIC access on the anonymous HTTPS deployment

Open `/authorize` on the same HTTPS origin and use your own TDIC account or
Token to obtain a personal Bearer key. Configure that key in the MCP client
and keep the existing `/mcp` address. Without a key, the address offers the
public tool catalogue. A rejected key never selects the anonymous namespace.

Each TDIC account can hold one active binding for up to one hour. Its
permissions are verified by TDIC, and protected operations recheck the
required role within the verified binding scope. Reauthorize to add newly
granted roles. A binding owns its own MCP sessions, provider credentials,
and result resources. Send authenticated `GET /tdic-session` to see its
expiry and permissions at binding. Use the authorization page or authenticated
`DELETE /tdic-session` to revoke the binding. A server restart ends active
bindings.

Operators can set `EP_HTTP_AUDIT_DIR` to a private, persistent directory
writable by the server UID. The service records binding lifecycle, access
denials, tool outcomes and resource reads. Audit entries use an account
pseudonym and a binding identifier, with no credentials, session secrets,
resource URIs, arguments or result bodies.

For OAuth-capable agents, add the HTTPS URL shown on the authorization page
(the deployed MCP origin followed by /mcp/tdic) and start OAuth login from the
agent. Use the browser to authorize with TDIC. Codex CLI example:

    codex mcp add ep_tdic --url <HTTPS-MCP-URL>
    codex mcp login ep_tdic --oauth-client-registration dcr

Agents that support dynamic public client registration with a loopback
callback can use the same URL. Agents can also use the existing Bearer flow.

Clients already configured with the anonymous /mcp URL can use their
built-in OAuth login on that same registration. The anonymous runtime
configuration advertises both URLs. A fresh connection with a valid Bearer
starts in live EP mode. It runs live queries with tool arguments and only
loads a startup WXT snapshot when an explicit window is supplied. Anonymous
connections retain their public tool list, and no tool invokes OAuth login.

The account shares a single access Bearer across agents. OAuth access is
issued for up to five minutes and can refresh while the underlying TDIC
binding remains valid (up to one hour). When the binding expires, authorize
again in the browser through the agent. An authenticated DELETE to /mcp/tdic
with the Mcp-Session-Id header closes that MCP session. DELETE to
/tdic-session revokes the account binding across all MCP sessions.

To recover a lost MCP key, select the replacement checkbox on the authorization
page and verify the same TDIC account again. API clients can send
`X-EP-Replace-Binding: true` on the same-origin `POST /authorize` request.
Successful replacement revokes the previous binding for that account, including
its MCP sessions and result URIs. Other accounts keep their bindings.

### Discover identifiers for public observations and products

Use `get_ep_products` inventory with an EP target name or a known ObsID.
The `astroquery` backend searches the ESA archive by target name or ObsID.
Copy the exact returned ObsID, including leading zeros, into EP OpenAPI
inventory. For FXT, use `instrument="FXT"` and optionally `detnam="FXTA"`
or `"FXTB"`. A known version can further narrow the probes.

For WXT, find a matching ObsID and its CMOS detector in the observed
coverage results. Pass both to `get_ep_observation` with `instrument="WXT"`
for the version keys, or pass them to inventory to perform this lookup first.
Copy a confirmed `manifest_queries` entry into a manifest request. WXT version
navigation and the existence of a catalogue row do not establish file access.
If the WXT Notice capture is absent, `get_ep_alerts` and `search_gcn_context`
can find related publications with their own query scopes.

For candidate normalization, the explicit SO field takes precedence. The
documented notebook serializer exposes its SO key as `id`. For other rows,
a recognized TDIC link can supply the SO when it matches the candidate key,
or when multiple supplied link fields agree. SO evidence is attributed to
its source field. Candidate, association and observation identifiers remain
distinct.
