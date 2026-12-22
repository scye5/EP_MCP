# 安装并连接 EP MCP

> [!NOTE]
> 最简单的方式是把仓库 URL 交给本地智能体，请它按本教程安装并连接 EP MCP。以下步骤不一定是必须的。

在包含 `pyproject.toml` 和 `uv.lock` 的仓库根目录运行以下命令。首次安装需要访问软件包索引或使用已有的 uv 缓存。安装后，Linux 和 macOS 的可执行文件为 `.venv/bin/ep-mcp`，Windows 为 `.venv\Scripts\ep-mcp.exe`。[uv 安装说明](https://docs.astral.sh/uv/getting-started/installation/)

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

## Streamable HTTP 测试模式

启动合成数据服务，在同一主机的 Streamable HTTP MCP 客户端中填写 `http://127.0.0.1:8765/mcp`。

```sh
uv run --frozen ep-mcp --transport streamable-http --http-port 8765 --ep-mode fixture --archive-mode fixture
```

`stdio` 仍是默认传输方式。HTTP 服务绑定回环地址，保存会话独立的结果，支持客户端关闭会话及空闲超时。停止服务使用 Ctrl+C。集群公网部署需先确认平台的服务托管权限、HTTPS 网关和客户端认证机制。

测试公开科学档案时，可使用明确标记为合成数据的离线 EP 快照，将档案模式切换为 live，同时使用 fixture EP 覆盖、产品清单和观测数据。公开档案结果保留实际来源和查询状态。

```sh
uv run --frozen ep-mcp --transport streamable-http --ep-mode offline \
  --offline-record-path src/ep_mcp/adapters/data/synthetic_export.json \
  --archive-mode live --ep-coverage-mode fixture --ep-product-mode fixture \
  --ep-observation-mode fixture
```

## Docker 部署

在仓库根目录构建 Linux 容器镜像。镜像使用 Python 3.12 和 `uv.lock` 安装锁定依赖，不包含本地 EP 导出、测试结果和凭据。

```sh
docker build -t ep-mcp:0.1.0b2 .
docker run --rm -p 127.0.0.1:8765:8765 ep-mcp:0.1.0b2
```

默认以 fixture Streamable HTTP 模式启动，客户端使用 `http://127.0.0.1:8765/mcp`。公开科学档案模式通过以下命令启用。

```sh
docker run --rm -p 127.0.0.1:8765:8765 \
  ep-mcp:0.1.0b2 --transport streamable-http --http-public-archives
```

容器内部默认监听 `0.0.0.0`，宿主机端口映射限定为回环地址。直接运行 Python 安装包时默认仍为 `127.0.0.1`。可使用 `--http-bind-host` 或 `EP_HTTP_BIND_HOST` 配置监听地址。在经授权的 HTTPS 网关后部署时，配置实际代理 Origin，将私有服务访问令牌和 TDIC Token 通过运行时环境注入，真实导出通过只读挂载提供。

```sh
docker run --rm -i ep-mcp:0.1.0b2 --transport stdio --ep-mode fixture
docker save -o ep-mcp-0.1.0b2.tar ep-mcp:0.1.0b2
docker load -i ep-mcp-0.1.0b2.tar
```

Altair 的 OCI 容器运行时和公网接入方式需按平台配置确认。

## 准备候选体快照

[候选体快照](docs/examples/candidates.json)包含五条真实的 WXT 已处理记录。文件以 `context` 描述来源，以 `records` 保存候选体。教程从快照中选用 HD 14784（`3181374`）演示完整流程。

同结构的原生 WXT 候选表可以用以下命令在本地转换。脚本支持 UTF-8 CSV 和 XLSX。

```sh
uv run --frozen python examples/convert_candidates.py /path/to/wxt_so.csv --output candidates.json
```

多工作表 XLSX 加 `--sheet "WXT"`，将 `WXT` 替换为实际表名。重复传入 `--candidate-id` 可选取指定记录。脚本保留原始列值和标识符，要求输出记录的 EP `id` 有效且唯一。`--origin` 和 `--release` 可补充来源与数据版本。[转换脚本](examples/convert_candidates.py)

## 连接客户端

教程使用 `--ep-mode offline` 读取本地快照，并用 `--archive-mode live` 实时查询公共档案。候选体读取无需 EP 账号或 TDIC 凭据。档案请求会发送坐标、名称或时间范围。若只检查文件导入，可设 `--archive-mode offline`，运行列表、单条读取和测量检查。[运行模式](docs/configuration-cn.md) · [安全和访问](SECURITY-cn.md)

在支持 stdio 的本地客户端中添加以下配置，把可执行文件和候选文件替换成绝对路径。Windows 的 JSON 路径需要转义反斜杠。换用自己的表时，把最后一个参数改成转换生成的 `candidates.json`，然后重启服务。

```json
{
  "mcpServers": {
    "ep-mcp": {
      "command": "/absolute/path/EP_MCP/.venv/bin/ep-mcp",
      "args": [
        "--ep-mode", "offline",
        "--archive-mode", "live",
        "--offline-record-path", "/absolute/path/EP_MCP/docs/examples/candidates.json"
      ]
    }
  }
}
```

### For DeepSeek Harness

在本机运行的 Harness Web 或 Desktop 中，打开设置里的 MCP 服务器管理，添加并启用一个服务器。按下表填写，保存后即可在 Harness 对话中调用。

| 字段      | 值                                                                                                                     |
| --------- | ---------------------------------------------------------------------------------------------------------------------- |
| Name      | `ep-mcp`                                                                                                               |
| Transport | `stdio`                                                                                                                |
| Command   | 安装目录下可执行文件的完整路径，如 `\Projects\EP_MCP\.venv\Scripts\ep-mcp.exe` 或 `/home/user/EP_MCP/.venv/bin/ep-mcp` |
| Args      | `--ep-mode`, `fixture`, `--archive-mode`, `fixture` （依次输入四个独立参数）                                           |

[DeepSeek Harness MCP 配置](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-manager/README.md)

### For Codex

如果使用 Codex 桌面应用，在设置的 MCP 服务器页面添加本地 STDIO 服务器，使用上表中的名称、命令和参数，保存并重启。如果使用 Codex CLI，在 EP MCP 项目根目录运行与你的系统对应的一条命令。

**Windows PowerShell**

```powershell
codex mcp add ep-mcp -- (Resolve-Path '.venv\Scripts\ep-mcp.exe').Path --ep-mode fixture --archive-mode fixture
```

**macOS / Linux**

```sh
codex mcp add ep-mcp -- "$PWD/.venv/bin/ep-mcp" --ep-mode fixture --archive-mode fixture
```

打开新的 Codex 会话，输入 `/mcp` 查看连接状态。 [Codex MCP](https://developers.openai.com/codex/mcp)

### 验证首次调用

在所选客户端的对话中输入：

> 请用 EP MCP 的 `list_ep_candidates` 列出两个候选体，再用 `validate_ep_measurements` 检查 `SIM-001`。

确认对话中出现两次工具调用及返回结果。这些结果来自随附的合成案例。

## 运行工具并检查结果

先读取 `ep://capabilities`，确认 EP 模式为 `offline`、档案模式为 `live`。快照查证示例使用 HD 14784（`3181374`）。结果列记录了一次完整联网查证的示例，档案内容和服务状态会随时间变化。[工具和资源参考](docs/tools_reference-cn.md)

运行表中的 EP 在线查询时，将以下参数追加到服务器启动命令并重新连接。授权查询还需在服务器进程的环境变量 `EP_TDIC_TOKEN` 中配置有相应权限的凭据。

~~~text
--ep-product-mode live --ep-coverage-mode live --ep-observation-mode live --ep-candidate-discovery-live
~~~

公开 FXT 示例使用 FRB 20190520B。请将 ObsID 作为字符串传入。坐标和时间取自光变曲线的 FITS 头，覆盖查询使用 ICRS。四条窗口属于同一次观测；相同探测器和版本还返回三级 IMG、ARF、RMF 和二级 PDS 产品引用。[FXT 样本](docs/examples/fxt_cand.json)

| 工具                              | 参数                                                                       | 结果                                                                  |
| --------------------------------- | -------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| `list_ep_candidates`              | `{"limit":2}`                                                              | 返回快照中的前两个候选 ID，包括 `3181374`。                           |
| `get_ep_candidate`                | `{"candidate_id":"3181374"}`                                               | 返回 HD 14784 的 WXT 记录，采用 210″ 的默认搜索半径。                 |
| `validate_ep_measurements`        | `{"candidate_id":"3181374"}`                                               | 返回测量检查报告，标注实际提供的字段、缺失字段和适用的默认值。        |
| `search_catalog_counterparts`     | `{"candidate_id":"3181374"}`                                               | 返回 SIMBAD、NED 和 Gaia 的候选对应体及角距离。                       |
| `search_xray_counterparts`        | 下方的位置参数                                                             | 查询 ROSAT 2RXS 和 eROSITA DR1 主表。示例返回了 ROSAT 探测。          |
| `get_historical_xray_constraints` | 下方的位置参数                                                             | 返回 HiLIGT 的 ROSAT 历史测量，以及各档案的覆盖情况。                 |
| `search_gcn_context`              | `{"name":"HD 14784","literal_name":true}`                                  | 源名短语查询正常结束，本次没有匹配通报。                              |
| `assess_stellar_flare`            | `{"candidate_id":"3181374","counterpart_id":"HD 14784"}`                   | 用目录结果中的标识符做条件评估。本次结果为 `insufficient_evidence`。  |
| `assess_agn`                      | `{"candidate_id":"3181374","counterpart_id":"HD 14784"}`                   | 分别评估 AGN 宿主和暂现活动。本次活动评估为 `insufficient_evidence`。 |
| `vet_ep_candidate`                | `{"candidate_id":"3181374","gcn":{"name":"HD 14784","literal_name":true}}` | 本次综合查证返回 `ok`，十项档案查询均为 `query_complete: true`。      |
| `get_data_inventory` | `{"target_name":"EP241101a"}` | 按名称或 ObsID 列出可访问的产品元数据，不下载文件。用法见下方。 |
| `get_data_product_reference` | `{"instrument":"FXT","obs_id":"06800001704","level":3,"detnam":"FXTA","version":"01","product_type":"LC"}` | `ok`，HTTP 200。返回一条光变曲线记录及 `result.manifest.items[0].download_url`。下载返回 200，文件为 89,280 字节。 |
| `check_ep_coverage` | `{"instrument":"FXT","ra_deg":240.51778435664144,"dec_deg":-11.28814766792375,"start_time":"2026-08-14T10:30:22.890Z","end_time":"2026-08-14T11:17:01.844Z"}` | `ok`，`covered`。1 个 ObsID，4 条窗口，时间并集 2798.954 秒。 |
| `search_fxt_observations` | `{"position":{"ra_deg":240.5177917,"dec_deg":-11.2881441,"frame":"FK5_J2000"},"window":{"start":"2026-08-14T10:30:22.890Z","end":"2026-08-14T11:17:01.844Z"}}` | `ok`，查回 `06800001704`。FXTA、FXTB 各有 `01`、`02` 两个版本，`result_complete=true`。 |
| `get_ep_observation` | `{"so_id":3181276}` | 无凭据时返回 `unavailable / missing_credential`。SO 详情需要 TDIC，授权成功响应的字段仍待验证。 |
| `list_ep_transient_candidates` | `{"start":"2026-11-26T21:50:00Z","end":"2026-11-26T22:10:00Z","cone":{"center":{"ra_deg":35.546,"dec_deg":-0.629,"frame":"FK5_J2000"},"radius":0.1,"unit":"deg"}}` | EP261126a。缺少本地 TDIC 凭据时返回 `unavailable`，工具在发出候选体查询前停止。直接匿名请求该接口返回 403。 |
| `search_ep_alerts` | `{"window":{"start":"2025-08-02T10:20:00Z","end":"2025-08-02T11:10:00Z"},"cone":{"center":{"ra_deg":303.321,"dec_deg":24.814,"frame":"FK5_J2000"},"radius":0.1,"unit":"deg"}}` | EP250802a。工具已注册，返回 `unavailable`、`result.status=unsupported`、`items=null`。Swagger 尚无原生告警搜索。 |
| `get_ep_alerts` | `{"obs_id":"06800000790"}` | EP250802a 的 WXT ObsID。使用 `--ep-alerts-live` 查询公开 GCN Circular 和 ATel。TDIC FXT 原生告警源返回 `unsupported`。 |
| `get_ep_observation_plan` | — | 未注册，没有可调用的 MCP 参数。Swagger 覆盖端点实测拒绝 `mode=planned`（HTTP 422）。 |

两个按位置查询的工具共用以下参数。

```json
{"position":{"ra_deg":35.879,"dec_deg":22.452,"frame":"FK5_J2000"},"radius_arcsec":210}
```

**测量能段和缺失字段。** 教程快照中各候选体的测量能段落在 0.1–6.0 keV 的总范围内。每条通量测量的实际能段以对应数据和元数据为准。快照省略了逐条能段。随附配置对此使用 0.1–6.0 keV 作为 WXT 默认值，并在报告中标为 `inferred`。定量比较通量前，先核对实际测量能段。候选记录可以缺少可选字段。比如缺少通量会限制通量比较，已有坐标和搜索半径仍可用于档案查询。`validate_ep_measurements` 的 `partial` 描述测量信息的检查范围，综合查证有自己的状态。

在同一 MCP 连接中读取 `details.uri`，查看完整报告与数据出处。检查 `provider_outcomes` 中各档案的状态和 `query_complete`。`empty` 可以表示已完成但结果为空，例如本次的 GCN 查询。

### 按目标名称或 ObsID 查看产品清单

调用 `get_data_inventory` 时，以下两组参数任选一组，无需填写 Level、探测器、版本或产品类型。

- 按名称查询两次已关联的观测：`{"target_name":"EP241101a"}`
- 只查其中一次观测：`{"obs_id":"06800000197"}`。ObsID 使用 11 位字符串，以保留前导零。

先看 `result.obs_ids` 确认匹配到的观测，再看 `result.tables`。每张表按 ObsID、仪器、探测器和版本分组。`markdown` 可直接展示**类型、Level、文件、大小**四列；程序可以读取 `rows` 中的完整文件名和字节数。大小未提供时显示“未提供”。

每次最多查八组选择器。若 `result.next_offset` 为 8，用 `{"target_name":"EP241101a","offset":8}` 继续；以后使用每次实际返回的值，直到它为 `null`。若单个选择器的 `manifest.page.has_more` 为真，用该项的选择器和 `manifest.page.next_cursor` 作为 `cursor` 调用 `get_data_product_reference`，读取该选择器的后续文件。

默认 fixture 模式只展示内置样本。EP241101a 有两条预置观测关联，样本中没有对应的产品清单，因此会返回两个 ObsID 和空表。要查询在线清单，使用 `--ep-product-mode live` 启动并重新连接。其他名称依赖当前候选快照的别名；若 `obs_ids` 为空，可改用已知 ObsID。用 `result.scope` 和 `result.selections` 核对版本范围和查询状态，不能从空表推断档案没有产品。

### 保存并阅读完整查证档案

在仓库根目录运行以下命令。示例客户端调用 `vet_ep_candidate`，随即在同一 MCP 连接中读取 `details.uri`，将完整 JSON 保存到本地。

```sh
uv run --frozen python examples/vet_candidate.py docs/examples/candidates.json 3181374 --gcn-name "HD 14784" --archive-mode live --output data/hd14784-dossier.json
```

打开 `data/hd14784-dossier.json` 阅读证据。查看 `association` 中的候选对应体、`history` 中的 X 射线测量和覆盖、`gcn_queries` 中的通报查询，以及 `hypotheses` 和 `limitations` 中的评估与限制。脚本同时显示 MCP 状态和保存路径。状态为 `partial` 时，文件仍包含已取得的证据和未完成查询的诊断。[示例客户端](examples/vet_candidate.py)

## 使用 MCP Inspector

安装 Node.js 和 npm 后，在仓库根目录启动 Inspector。Windows 使用 `.venv\Scripts\ep-mcp.exe`。

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 \
  "$PWD/.venv/bin/ep-mcp" --ep-mode offline --archive-mode live \
  --offline-record-path "$PWD/docs/examples/candidates.json"
```

打开 Inspector 显示的本地 URL，连接后在 Tools 中运行上面的调用，并在同一连接的 Resources 中读取档案。[MCP Inspector](https://github.com/modelcontextprotocol/inspector) · [故障排查](docs/troubleshooting-cn.md)
