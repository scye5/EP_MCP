# Install and connect EP MCP

> [!NOTE]
> You can also give your local agent the repository URL and ask it to follow this guide.

Run these commands from the repository root, which contains `pyproject.toml` and `uv.lock`. The first install needs access to the package index or an existing uv cache. The installed executable is `.venv/bin/ep-mcp` on Linux and macOS and `.venv\Scripts\ep-mcp.exe` on Windows. [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

## Prepare a candidate snapshot

The [candidate snapshot](docs/examples/candidates.json) contains five real, processed WXT records. The `context` object describes the source, and `records` contains the candidates. The walkthrough uses HD 14784 (`3181374`) for all candidate-specific calls.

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

## Connect a client

The tutorial uses `--ep-mode offline` to load the five real records and `--archive-mode live` to query public archives. Reading the snapshot requires no EP account or TDIC credentials. Archive requests send coordinates, names, or time ranges. To check the import alone, set `--archive-mode offline` and run the list, retrieval, and measurement tools. [Configuration](docs/configuration.md) · [Security and access](SECURITY.md)

In a client that supports stdio MCP servers, use the following configuration with absolute paths to the executable and snapshot. On Windows, escape backslashes in JSON. For your own table, point the last argument at the generated `candidates.json` and restart the server.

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

- **DeepSeek Harness** Add a stdio server in MCP server management and enter the name, command, and separate arguments above. [Harness MCP configuration](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-manager/README.md)
- **Codex** Add a local stdio server in MCP settings. With Codex CLI, run the command for your operating system from the repository root. [Codex MCP](https://developers.openai.com/codex/mcp)

**Linux / macOS**

```sh
codex mcp add ep-mcp -- "$PWD/.venv/bin/ep-mcp" --ep-mode offline --archive-mode live --offline-record-path "$PWD/docs/examples/candidates.json"
```

**Windows PowerShell**

```powershell
codex mcp add ep-mcp -- (Resolve-Path '.venv\Scripts\ep-mcp.exe').Path --ep-mode offline --archive-mode live --offline-record-path (Resolve-Path 'docs/examples/candidates.json').Path
```

## Run the tools and check their results

Read `ep://capabilities` and confirm that EP mode is `offline` and archive mode is `live`. All candidate-specific calls below use HD 14784 (`3181374`). The results show an example of a completed live investigation. Archive contents and availability can change. [Tools and resources](docs/tools_reference.md)

| Tool | Input | Result |
| --- | --- | --- |
| `list_ep_candidates` | `{"limit":2}` | Returns the first two candidate IDs in the snapshot, including `3181374`. |
| `get_ep_candidate` | `{"candidate_id":"3181374"}` | Returns the HD 14784 WXT record with the default 210″ search radius. |
| `validate_ep_measurements` | `{"candidate_id":"3181374"}` | Returns a measurement report that identifies supplied fields, missing fields, and applicable defaults. |
| `search_catalog_counterparts` | `{"candidate_id":"3181374"}` | Returns SIMBAD, NED, and Gaia alternatives and their separations. |
| `search_xray_counterparts` | Position input below | Searches ROSAT 2RXS and eROSITA DR1 Main. This run returned ROSAT detections. |
| `get_historical_xray_constraints` | Position input below | Returns the HiLIGT ROSAT historical measurements and the archives' coverage information. |
| `search_gcn_context` | `{"name":"HD 14784","literal_name":true}` | The source-name phrase search completed with no matching circulars in this run. |
| `assess_stellar_flare` | `{"candidate_id":"3181374","counterpart_id":"HD 14784"}` | Uses the identifier from the catalogue response for a conditional assessment. This run returned `insufficient_evidence`. |
| `assess_agn` | `{"candidate_id":"3181374","counterpart_id":"HD 14784"}` | Assesses the AGN host and transient separately. The activity assessment returned `insufficient_evidence`. |
| `vet_ep_candidate` | `{"candidate_id":"3181374","gcn":{"name":"HD 14784","literal_name":true}}` | This run returned `ok` with `query_complete: true` for all ten archive queries. |

Use this position input for both X-ray lookup tools.

```json
{"position":{"ra_deg":35.879,"dec_deg":22.452,"frame":"FK5_J2000"},"radius_arcsec":210}
```

**Measurement bands and missing fields.** The candidates in the tutorial snapshot have measurement bands within an overall range of 0.1–6.0 keV. Each flux measurement has its own band, given by the corresponding data and metadata. The snapshot omits individual measurement bands, so the bundled configuration applies the 0.1–6.0 keV WXT default and labels it `inferred`. Check the actual measurement bands before comparing fluxes quantitatively. Optional fields may be absent. Missing flux limits flux comparisons, for example, while supplied coordinates and a search radius still allow archive searches. A `partial` measurement report describes the scope of `validate_ep_measurements`. The archive investigation reports its own status.

Read `details.uri` in the same MCP connection to inspect the full report and its provenance. Check each archive's status and `query_complete` in `provider_outcomes`. A completed query can return `empty`, as the GCN query did in this example.

### Save and read the full dossier

Run this command from the repository root. The example client calls `vet_ep_candidate`, reads `details.uri` over the same MCP connection, and saves the complete JSON resource locally.

```sh
uv run --frozen python examples/vet_candidate.py docs/examples/candidates.json 3181374 --gcn-name "HD 14784" --archive-mode live --output data/hd14784-dossier.json
```

Open `data/hd14784-dossier.json` to inspect the evidence. Use `association` for candidate counterparts, `history` for X-ray measurements and coverage, `gcn_queries` for circular searches, and `hypotheses` and `limitations` for assessments and their constraints. The script also prints the MCP status and output path. A `partial` dossier still contains the evidence obtained and diagnostics for unfinished queries. [Example client](examples/vet_candidate.py)

## Use MCP Inspector

With Node.js and npm installed, launch Inspector from the repository root. On Windows, use `.venv\Scripts\ep-mcp.exe`.

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 \
  "$PWD/.venv/bin/ep-mcp" --ep-mode offline --archive-mode live \
  --offline-record-path "$PWD/docs/examples/candidates.json"
```

Open the local URL shown by Inspector and connect. Run the calls above in Tools and open the returned dossier in Resources before closing the connection. [MCP Inspector](https://github.com/modelcontextprotocol/inspector) · [Troubleshooting](docs/troubleshooting.md)
