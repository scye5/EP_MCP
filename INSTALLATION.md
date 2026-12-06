# Install and connect EP MCP


> [!NOTE]
> The simplest way is to tell your agent the URL of this repo and ask agent to install ep-mcp. The following steps are not necessarily required. 



Use an authorized checkout of the source, Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/getting-started/installation/). The first installation needs access to the package index or a populated uv cache. Running the synthetic example requires neither network access nor an EP account.

From the directory containing `pyproject.toml` and `uv.lock`, run:

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

uv can discover or install CPython 3.12. To use a specific existing interpreter, pass its absolute path to `--python`. The executable is `.venv/bin/ep-mcp` on Linux and macOS and `.venv\Scripts\ep-mcp.exe` on Windows. See the release report for the tested platforms.

## Use EP MCP with Agents

After the installation above, follow the steps for your own client. Either client can launch EP MCP directly on your machine. On Windows, use PowerShell. The examples use synthetic data and require no EP account.

### For DeepSeek Harness

In a locally running Harness Web or Desktop profile, open the MCP server manager in Settings. Add and enable a server with the following values, then save it for use in a Harness chat.

| Field     | Value                                                                                                                                 |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| Name      | `ep-mcp`                                                                                                                              |
| Transport | `stdio`                                                                                                                               |
| Command   | Absolute path to the installed executable, e.g. `C:\Projects\EP_MCP\.venv\Scripts\ep-mcp.exe` or `/home/user/EP_MCP/.venv/bin/ep-mcp` |
| Args      | `--ep-mode`, `fixture`, `--archive-mode`, `fixture` (four separate arguments, in order)                                               |

[DeepSeek Harness MCP configuration](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-manager/README.md)

### For Codex

In the Codex desktop app, add a local STDIO server in Settings under MCP servers using the name, command and arguments in the table above. Save and restart. For Codex CLI, run the command for your operating system from the EP MCP project root.

**Windows PowerShell**

```powershell
codex mcp add ep-mcp -- (Resolve-Path '.venv\Scripts\ep-mcp.exe').Path --ep-mode fixture --archive-mode fixture
```

**macOS / Linux**

```sh
codex mcp add ep-mcp -- "$PWD/.venv/bin/ep-mcp" --ep-mode fixture --archive-mode fixture
```

Open a new Codex session and enter `/mcp` to check the connection. [Codex MCP](https://developers.openai.com/codex/mcp)

### Verify the first tool call

Send this message in your chosen client:

> Use the EP MCP tool `list_ep_candidates` to list two candidates, then call `validate_ep_measurements` for `SIM-001`.

Check that both tool calls appear in the conversation and return results. The results come from the bundled synthetic cases.

## Other local MCP clients

Use a client that launches stdio MCP servers. In clients with an `mcpServers` configuration, add this entry, replacing the executable path with the actual absolute path. On Windows, escape backslashes in JSON.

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

Restart the client or reload its server configuration. Discover the server's tools, call `list_ep_candidates` with `{"limit":2}`, then run `validate_ep_measurements` with `{"candidate_id":"SIM-001"}`. Open the resource at `details.uri` through the same connection. The server uses stdin and stdout for protocol messages and sends JSON diagnostics to stderr. Directly launching it in a shell waits for an MCP client to send messages.

## Try MCP Inspector

The historical Inspector recipe uses Node.js 24 and Inspector 2.17.0. With Node and npm installed, run from the checkout:

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 \
  "$PWD/.venv/bin/ep-mcp" --ep-mode fixture --archive-mode fixture
```

Use Inspector's displayed local URL and connect to the stdio server. In Tools, run `vet_ep_candidate` for `SIM-001`, then use Resources to read the returned URI with the connection still open. The inspector download requires network access. Its CLI discovery starts a fresh MCP connection per invocation.

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 --cli --format json \
  --method tools/list --strict -- "$PWD/.venv/bin/ep-mcp" \
  --ep-mode fixture --archive-mode fixture
```

See [configuration](docs/configuration.md) for offline and live modes and [troubleshooting](docs/troubleshooting.md) for setup errors. [MCP Inspector](https://github.com/modelcontextprotocol/inspector)
