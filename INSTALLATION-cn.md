# 安装并连接 EP MCP
> [!NOTE]
> 最简单的方式是告诉智能体本仓库的URL，并让其安装，以下流程不一定是必须的.



请使用已获授权的源代码检出目录、Python 3.11 或更高版本，以及 [uv](https://docs.astral.sh/uv/getting-started/installation/)。首次安装需要访问软件包索引或已填充内容的 uv 缓存。运行合成示例无需网络连接或爱因斯坦探针账户。

在包含 `pyproject.toml` 和 `uv.lock` 的目录中运行：

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

uv 可以查找或安装 CPython 3.12。若要使用指定的现有解释器，请将其绝对路径传给 `--python`。在 Linux 和 macOS 上，可执行文件位于 `.venv/bin/ep-mcp`；在 Windows 上位于 `.venv\Scripts\ep-mcp.exe`。已测试的平台请参阅发布报告。

## 使用自己的 EP 候选体表

### 1. 准备候选体文件

先用下面的合成示例练习，将它保存为 UTF-8 编码的 `candidates.json`。一个文件代表一份快照，`context` 描述整份导出的来源，`records` 中每个对象是一条已处理候选体记录。

```json
{
  "context": {
    "origin": "Tutorial example",
    "release": "tutorial-v1",
    "serializer": "native",
    "retrieved_at": "2025-01-02T00:00:00Z",
    "instrument": "WXT",
    "synthetic": true
  },
  "records": [
    {
      "id": "DEMO-001",
      "obs_id": "00001",
      "ra": 2,
      "dec": -4,
      "obs_time": "2025-01-01T10:00:00Z",
      "flux": null
    }
  ]
}
```

使用真实数据时，替换示例记录，填写实际来源、数据版本和带时区的提取时间，并设置 `synthetic` 为 `false`。`serializer` 可填 `native`、`NotebookQuickToolSO` 或 `unknown`。如果来源是 CSV 或 FITS 候选体表，先核对列名和单位，再导出为上述 JSON 结构。原始事件文件不能直接用于此入口。

保留 EP `id` 的原始类型和字符串前导零。`so_id`、`source_id`、`obs_id` 各用自己的字段。按 ID 查询时，同一快照中该 ID 应唯一。`ra`、`dec` 采用 J2000 度数，`obs_time` 使用带时区的时间，`flux` 单位为 erg cm⁻² s⁻¹。保留 `pos_err` 在来源序列化格式中的原值。保留缺失字段和显式 `null` 的区别，零只用于真实零值。

### 2. 让客户端启动本地服务

在下文任一客户端的 stdio 配置中，`command` 填已安装的 `ep-mcp` 可执行文件的绝对路径，`args` 填下面的数组。把最后一项替换为服务进程可读取的文件绝对路径。

```json
["--ep-mode", "offline", "--archive-mode", "offline", "--offline-record-path", "/absolute/path/candidates.json"]
```

也可以在项目根目录用 Codex CLI 注册。将 `candidates.json` 放在当前目录，按操作系统选一条命令。

**Linux / macOS**

```sh
codex mcp add ep-local -- "$PWD/.venv/bin/ep-mcp" --ep-mode offline --archive-mode offline --offline-record-path "$PWD/candidates.json"
```

**Windows PowerShell**

```powershell
codex mcp add ep-local -- (Resolve-Path ".venv\Scripts\ep-mcp.exe").Path --ep-mode offline --archive-mode offline --offline-record-path (Resolve-Path "candidates.json").Path
```

重新加载客户端，读取 `ep://capabilities` 确认当前数据源，调用 `list_ep_candidates`（`{"limit":2}`），再把返回的 ID 传给 `get_ep_candidate`。上例应返回 `DEMO-001`。替换文件后重启服务以载入新快照。离线档案查询返回 `unavailable`；如有权向第三方发送坐标、名称或查询时间窗，可仅将 `--archive-mode` 改为 `live` 后重启。使用获授权 TDIC 时间窗及凭据的方式见[配置指南](docs/configuration-cn.md)。

### 3. 在对话中使用全部十个工具

以下案例可在下文的 fixture 模式使用 `SIM-001` 练习。分析自己的数据时，从列表选取实际 ID、坐标和名称，对应源 ID 从目录查询结果选取。逐项可复制的 JSON 参数见[工具和资源参考](docs/tools_reference-cn.md)。

| 工具 | 对话示例 |
| --- | --- |
| `list_ep_candidates` | 列出前两条候选体，有下一页时告诉我游标。 |
| `get_ep_candidate` | 读取第一条的 EP ID、观测时间和原始字段。 |
| `validate_ep_measurements` | 检查这条记录的通量和定位误差，指出缺失值和推定值。 |
| `search_catalog_counterparts` | 列出该位置附近的 SIMBAD、NED、Gaia 对应源及角距离。 |
| `search_xray_counterparts` | 在 J2000 赤经 2°、赤纬 −4° 周围 90 角秒内查找 ROSAT 和 eROSITA 探测。 |
| `get_historical_xray_constraints` | 查询同一坐标和半径的历史 X 射线证据，分别列出测量、上限和指向记录。 |
| `search_gcn_context` | 按名称 SIM-001 查询 GCN 通报，给出匹配文本的出处。 |
| `assess_stellar_flare` | 从上一步返回的备选源中选定一个，使用其 counterpart_id 评估恒星耀发解释。 |
| `assess_agn` | 用同一个 counterpart_id 分别评估 AGN 宿主和本次暂现活动的证据。 |
| `vet_ep_candidate` | 综合审查 SIM-001，打开完整报告，说明哪些档案提供了证据。 |

在同一连接中打开返回的 `details.uri` 阅读详细证据。`partial` 表示部分结果可用，应查看各服务商状态；`unavailable` 不能作为未探测或无对应源的证据。

## 在智能体中使用

完成上面的安装后，只需按自己使用的客户端选择一条路径。两个客户端都能直接启动本机的 EP MCP。Windows 用户使用 PowerShell 即可。以下示例使用合成数据，无需 EP 账户。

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

## 其他本地 MCP 客户端

请使用能够启动 stdio MCP 服务器的客户端。在包含 `mcpServers` 配置的客户端中添加以下条目，并将可执行文件路径替换为实际的绝对路径。在 Windows 上，请在 JSON 中转义反斜杠。

```json
{
  "mcpServers": {
    "ep-mcp": {
      "command": "/absolute/path/EP_MCP/.venv/bin/ep-mcp",
      "args": ["--ep-mode", "fixture", "--archive-mode", "fixture"]
    }
  }
}
```

重启客户端或重新加载其服务器配置。发现服务器工具后，使用 `{"limit":2}` 调用 `list_ep_candidates`，再使用 `{"candidate_id":"SIM-001"}` 运行 `validate_ep_measurements`。通过同一连接打开 `details.uri` 指向的资源。服务器通过 stdin 和 stdout 收发协议消息，并将 JSON 诊断信息写入 stderr。直接在 shell 中启动服务器时，进程会等待 MCP 客户端发送消息。

## 试用 MCP Inspector

历史上的 Inspector 操作示例使用 Node.js 24 和 Inspector 2.17.0。安装 Node 和 npm 后，在检出目录中运行：

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 \
  "$PWD/.venv/bin/ep-mcp" --ep-mode fixture --archive-mode fixture
```

使用 Inspector 显示的本地 URL，并连接到 stdio 服务器。在 Tools 中对 `SIM-001` 运行 `vet_ep_candidate`，然后在连接仍保持打开时使用 Resources 读取返回的 URI。下载 Inspector 需要网络连接。通过其 CLI 进行发现时，每次调用都会新建 MCP 连接。

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 --cli --format json \
  --method tools/list --strict -- "$PWD/.venv/bin/ep-mcp" \
  --ep-mode fixture --archive-mode fixture
```

离线和实时模式请参阅[配置说明](docs/configuration-cn.md)，安装错误请参阅[故障排查](docs/troubleshooting-cn.md)。[MCP Inspector](https://github.com/modelcontextprotocol/inspector)
