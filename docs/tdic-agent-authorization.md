# Authorize desktop agents for TDIC

The standalone helper updates Codex, DeepSeek Harness, and Hermes from
one sign-in. All three connect directly to the hosted EP MCP at
`https://59.110.221.97:30765/mcp`.

## Run or renew

Install [uv](https://docs.astral.sh/uv/) and have a local Edge or Chrome browser.
On Windows, double-click `examples/Authorize-EP-MCP.cmd`. From a terminal
at the project root, use the following command.

```sh
uv run --script examples/ep_authorize.py --renew
```

Complete TDIC login in the browser window. The helper reads the personal
MCP key after authorization succeeds, checks `GET /tdic-session`, and displays
the verified grants and exact expiry. The authorization page handles your
TDIC login details. The helper uses the issued MCP key.

Use the same command to renew. The page shows that replacement invalidates
the preceding key and its sessions. Complete login to confirm replacement.
Reconnect clients still using the previous session.

The launcher auto-detects clients. To target a subset, pass `--clients`
followed by the selected names from `codex dsh hermes`. Run it as the same
OS user and in the same environment as the clients. Windows and WSL
clients have separate homes. The helper respects `CODEX_HOME`, `DSH_HOME`,
and `HERMES_HOME`.

## Credential storage

- **Codex** uses a local HTTP header helper backed by the OS credential
  vault. The installed version must support `http_headers_helper`.
- **DeepSeek Harness** uses a Cordis patch and its local credentials store.
  The profile needs the official MCP client with credential template support.
  Use `--dsh-profile web` or your actual profile name if you already configured
  EP MCP in that profile's patch.
- **Hermes** uses a header template and its agent environment file.
  Restart its session or gateway if it still holds the old connection.

The script updates the named `ep_mcp` server and preserves unrelated settings.
Run it from a trusted checkout. An agent running as your OS user has access
to files readable by that user.
