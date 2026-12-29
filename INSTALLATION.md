# Connect to EP MCP

## Remote access

Add the Streamable HTTP URL in the [HTTPS guide](docs/private-https.md) to your client. Public queries need no local installation or login. For TDIC, use OAuth or a personal Bearer key. Open a fresh session and check permissions with `get_runtime_config`.

Try `get_ep_products` with this public inventory query

```json
{"action":"inventory","query":{"target_name":"EP241101a"}}
```

Use a returned `manifest_queries` entry as `query` with `action="manifest"`. Preserve leading zeros in ObsIDs and versions. [Tool reference](docs/tools_reference.md)

## Local installation

Install [uv](https://docs.astral.sh/uv/) and run these commands from the repository root.

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

## Prepare a candidate snapshot

The [candidate snapshot](docs/examples/candidates.json) contains five real, processed WXT records. The `context` object describes the source, and `records` contains the candidates. The walkthrough uses HD 14784 (`3181374`) for the snapshot investigation.

| EP candidate ID | Name in the export |
| --- | --- |
| `3181374` | HD 14784 |
| `3181276` | HD 29501 |
| `3179104` | VW Cep |
| `3179024` | ACO 644 |
| `3174727` | AD Leo |

If you have a native WXT candidate table with the same columns, convert a UTF-8 CSV or XLSX locally to the `context` and `records` structure that EP MCP accepts.

```sh
uv run --frozen python examples/convert_candidates.py /path/to/wxt_so.csv --output candidates.json
```

For an XLSX with multiple worksheets, pass `--sheet "WXT"` using the actual worksheet name. Repeat `--candidate-id` to select specific records. The converter preserves native cell values and identifiers and checks that the selected EP `id` values are valid and unique. Use `--origin` and `--release` to supply the source and data release. [Conversion script](examples/convert_candidates.py)


## Configure a local stdio client

This example reads the local snapshot and sends coordinates, names or time windows to live archives. Set `--archive-mode` to `offline` to check the import alone. Replace both paths with absolute paths. On Windows use `.venv\\Scripts\\ep-mcp.exe` and escape backslashes in JSON.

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

## Check the example snapshot

| Tool | Input | Inspect |
| --- | --- | --- |
| `list_ep_candidates` | `{"limit":2}` | Candidate IDs and pagination |
| `validate_ep_measurements` | `{"candidate_id":"3181374"}` | Measurements, missing fields and defaults for HD 14784 |
| `vet_ep_candidate` | `{"candidate_id":"3181374","gcn":{"name":"HD 14784","literal_name":true}}` | Alternatives, historical constraints, reports and gaps |

### Save and read the full dossier

Run this command from the repository root. The example client calls `vet_ep_candidate`, reads `details.uri` over the same MCP connection, and saves the complete JSON resource locally.

```sh
uv run --frozen python examples/vet_candidate.py docs/examples/candidates.json 3181374 --gcn-name "HD 14784" --archive-mode live --output data/hd14784-dossier.json
```

Open `data/hd14784-dossier.json` to inspect the evidence. Use `association` for candidate counterparts, `history` for X-ray measurements and coverage, `gcn_queries` for circular searches, and `hypotheses` and `limitations` for assessments and their constraints. The script also prints the MCP status and output path. A `partial` dossier still contains the evidence obtained and diagnostics for unfinished queries. [Example client](examples/vet_candidate.py)


## Docker deployment

For production, pull the reviewed release from `ghcr.io/scye5/ep-mcp:https`. See the [HTTPS guide](docs/private-https.md) for publication, digest verification and startup. For local development, build from source.

```sh
docker build --target production -t ep-mcp:runtime-local .
```

For local-only archive testing on Linux with host networking, run `docker run --rm --network host ep-mcp:runtime-local --transport streamable-http --http-bind-host 127.0.0.1 --http-public-archives`. For stdio, run `docker run --rm -i ep-mcp:runtime-local --transport stdio --ep-mode offline`.

The container defaults to personal HTTPS with mandatory TLS, personal authentication and optional source IP restrictions. Binding to `0.0.0.0` requires a TLS certificate, private key and authentication. Never share a TDIC token across users.

Cluster OCI runtime and routing availability depend on platform configuration.


## Use MCP Inspector

With Node.js and npm installed, launch Inspector from the repository root. On Windows, use `.venv\Scripts\ep-mcp.exe`.

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 \
  "$PWD/.venv/bin/ep-mcp" --ep-mode offline --archive-mode live \
  --offline-record-path "$PWD/docs/examples/candidates.json"
```

Open the local URL shown by Inspector and connect. Run the calls above in Tools and open the returned dossier in Resources before closing the connection. [MCP Inspector](https://github.com/modelcontextprotocol/inspector) · [Troubleshooting](docs/troubleshooting.md)
