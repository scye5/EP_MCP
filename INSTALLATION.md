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

## Work with your own EP candidates

### 1. Prepare a candidate file

Save the synthetic example below as UTF-8 `candidates.json`. One file represents one snapshot. `context` describes the export, and each object in `records` is one processed candidate record.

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

For real data, replace the example rows, record the actual origin, release and timezone-aware retrieval time, and set `synthetic` to `false`. Set `serializer` to `native`, `NotebookQuickToolSO` or `unknown`. For a processed CSV or FITS table, check its column names and units before exporting it in this JSON structure. Raw event files cannot be used as input here.

Keep the native type of EP `id` and preserve leading zeros in strings. Keep `so_id`, `source_id` and `obs_id` separate. An ID lookup needs a unique match in the snapshot. Supply J2000 `ra` and `dec` in degrees, a timezone-aware `obs_time`, and `flux` in erg cm⁻² s⁻¹. Preserve `pos_err` in its source serializer’s units. Preserve omitted fields and explicit nulls separately, and use zero only for a reported zero.

### 2. Launch the local server from your client

In the stdio settings of any client below, set `command` to the absolute path of the installed `ep-mcp` executable and use this array for `args`. Replace the last argument with the absolute path to your file as seen by the server process.

```json
["--ep-mode", "offline", "--archive-mode", "offline", "--offline-record-path", "/absolute/path/candidates.json"]
```

Alternatively, register the server from the project root with Codex CLI. Put `candidates.json` in the current directory and choose the command for your platform.

**Linux / macOS**

```sh
codex mcp add ep-local -- "$PWD/.venv/bin/ep-mcp" --ep-mode offline --archive-mode offline --offline-record-path "$PWD/candidates.json"
```

**Windows PowerShell**

```powershell
codex mcp add ep-local -- (Resolve-Path ".venv\Scripts\ep-mcp.exe").Path --ep-mode offline --archive-mode offline --offline-record-path (Resolve-Path "candidates.json").Path
```

Reload the client, read `ep://capabilities` to confirm the source, call `list_ep_candidates` with `{"limit":2}`, then pass a returned ID to `get_ep_candidate`. The example file should yield `DEMO-001`. Restart the server after replacing the file. Offline archive calls return `unavailable`. If authorized to send coordinates, names or time windows to third parties, change `--archive-mode` to `live` and restart. For authorized TDIC windows and credentials see [configuration](docs/configuration.md).

### 3. Try all ten tools in chat

Try these requests with `SIM-001` in the fixture setup below. For your own data, use the ID, coordinates and name from your snapshot and choose counterpart IDs from catalogue results. For copyable JSON arguments for each call see the [tool and resource reference](docs/tools_reference.md).

| Tool | Example request |
| --- | --- |
| `list_ep_candidates` | List the first two candidates and show the cursor if another page exists. |
| `get_ep_candidate` | Show the first candidate’s EP ID, observation time and original fields. |
| `validate_ep_measurements` | Check its flux and positional error. Identify missing and inferred values. |
| `search_catalog_counterparts` | List nearby SIMBAD, NED and Gaia alternatives with their angular separations. |
| `search_xray_counterparts` | Search ROSAT and eROSITA within 90 arcseconds of J2000 RA 2°, Dec −4°. |
| `get_historical_xray_constraints` | At the same coordinates and radius, list historical measurements, upper limits and pointing records separately. |
| `search_gcn_context` | Search GCN Circulars for SIM-001 and show the provenance of matching text. |
| `assess_stellar_flare` | Use the counterpart_id of an alternative selected from the catalogue results to assess the stellar-flare hypothesis. |
| `assess_agn` | Use the same counterpart_id to assess evidence for an AGN host and for transient activity separately. |
| `vet_ep_candidate` | Vet SIM-001, open the full dossier and identify which archives contributed evidence. |

Open the returned `details.uri` on the same connection to inspect the evidence. For `partial`, check individual provider outcomes. An `unavailable` archive supplies no evidence of nondetection or catalogue absence.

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
