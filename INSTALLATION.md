# Install and connect EP MCP

Use an authorized checkout of the source, Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/getting-started/installation/). The first installation needs access to the package index or a populated uv cache. Running the synthetic example requires neither network access nor an EP account.

From the directory containing `pyproject.toml` and `uv.lock`, run:

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

uv can discover or install CPython 3.12. To use a specific existing interpreter, pass its absolute path to `--python`. The executable is `.venv/bin/ep-mcp` on Linux and macOS and `.venv\Scripts\ep-mcp.exe` on Windows. See the release report for the tested platforms.

## Connect a local MCP client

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
