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
