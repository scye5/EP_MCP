# EP_MCP
研启计划项目
## Run the EP candidate vetting server

From the repository, install the locked environment and launch either entrypoint.

```bash
uv sync --locked
uv run python -m ep_mcp --ep-mode fixture --archive-mode fixture
uv run ep-mcp --ep-mode fixture --archive-mode fixture
```

The process speaks MCP over stdio. Configure an MCP client's command as the absolute path to `.venv/bin/ep-mcp` and pass `--ep-mode fixture --archive-mode fixture` as arguments. The server writes JSON diagnostics to stderr and exits when the client closes stdin. Fixture mode needs neither credentials nor network access. Start with candidate `SIM-001`. Both the EP record and its matching archive evidence are synthetic.

| EP mode | Archive mode | Behavior |
| --- | --- | --- |
| `fixture` (default) | `fixture` (default) | Bundled synthetic EP records and synthetic archive replay |
| `offline` | `offline` (default for offline EP) | Read a local EP JSON export and report disconnected archives as unavailable |
| `offline` | `fixture` | Read the supplied export and query the explicitly synthetic archive replay |
| `offline` | `live` | Read the supplied export and query existing public archive adapters |

Set `EP_PROVIDER_MODE`, `EP_OFFLINE_RECORD_PATH`, and `EP_ARCHIVE_MODE` in the server process environment or use the corresponding flags. Supply an authorized processed EP export that the client may access, since results can include source fields. Selecting live EP mode exits with a configuration error. [Bundled JSON export format](src/ep_mcp/adapters/data/synthetic_export.json)

```bash
uv run ep-mcp --ep-mode offline --offline-record-path /path/to/export.json
uv run ep-mcp --ep-mode offline --offline-record-path /path/to/export.json \
  --archive-mode live --archive-timeout 30 --archive-concurrency 8
```

`--archive-timeout` (`EP_ARCHIVE_TIMEOUT`) bounds each archive operation, including time queued for a concurrency slot. `--archive-concurrency` (`EP_ARCHIVE_CONCURRENCY`) bounds concurrent archive operations in the process. Display all options with `ep-mcp --help`.

### MCP tools

| Tool | Example arguments in fixture mode |
| --- | --- |
| `list_ep_candidates` | `{"limit": 2}` |
| `get_ep_candidate` | `{"candidate_id": "SIM-001"}` |
| `search_catalog_counterparts` | `{"candidate_id": "SIM-001"}` |
| `search_xray_counterparts` | `{"position": {"ra_deg": 2, "dec_deg": -4, "frame": "FK5_J2000"}, "radius_arcsec": 90}` |
| `get_historical_xray_constraints` | `{"position": {"ra_deg": 2, "dec_deg": -4, "frame": "FK5_J2000"}, "radius_arcsec": 90}` |
| `search_gcn_context` | `{"name": "SIM-001"}` |
| `assess_stellar_flare` | `{"candidate_id": "SIM-001", "counterpart_id": "SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `assess_agn` | `{"candidate_id": "SIM-001", "counterpart_id": "SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `vet_ep_candidate` | `{"candidate_id": "SIM-001"}` |

Use `tools/list` for the input and output schemas. Candidate listing filters local observation timestamps with an optional `window` and returns its next local `cursor`. Catalogue search and vetting also accept a normalized `observation` or a `position`. With a position, provide a matching-frame `search` with `radius_override_arcsec` and a `rationale`. The maximum cone radius, including search padding, is 3,600 arcseconds. Use the identifiers returned in `alternatives` for stellar or AGN assessment. The assessment tools can reuse the `details.snapshot_id` from vetting in the same connection.

Inspect `structuredContent.status` for `ok`, `empty`, `partial`, `unavailable`, `invalid_input` or `error`. Provider outcomes retain warnings, coverage and continuation information. The current GCN tool searches Circulars by text or submission window. Historical point limits apply at the query centre. A ROSMASTER pointing carries its own coverage status.

The vetting tool returns a summary and a `details.uri` for the full JSON dossier. Large tool results use the same resource mechanism. Pass the URI to `resources/read` in the same connection. References expire when the process exits or evicts them. The server retains up to 16 results using a 16 MiB total cache, with an 8 MiB per-result limit.

### MCP Inspector

Use Node.js 24.22.1 and MCP Inspector 2.17.0 to reproduce the fixture checks. For the browser UI, launch Inspector from the repository, connect to the preconfigured stdio server, then use the Tools tab. Use the Resources tab and the returned URI to read a dossier during the same connection.

```bash
npx --yes @modelcontextprotocol/inspector@2.17.0 \
  "$PWD/.venv/bin/ep-mcp" --ep-mode fixture --archive-mode fixture
```

The Inspector CLI also verifies discovery and structured results over stdio.

```bash
inspect_ep() {
  npx --yes @modelcontextprotocol/inspector@2.17.0 --cli --format json \
    "$@" -- "$PWD/.venv/bin/ep-mcp" --ep-mode fixture --archive-mode fixture
}
inspect_ep --method tools/list --strict
inspect_ep --method tools/call --tool-name list_ep_candidates --tool-args-json '{"limit":2}'
inspect_ep --method tools/call --tool-name get_ep_candidate --tool-args-json '{"candidate_id":"SIM-001"}'
inspect_ep --method tools/call --tool-name search_catalog_counterparts --tool-args-json '{"candidate_id":"SIM-001"}'
inspect_ep --method tools/call --tool-name vet_ep_candidate --tool-args-json '{"candidate_id":"SIM-001"}'
```

Each Inspector CLI invocation creates a new stdio process. See the [M5.1 verification record](docs/DEVELOPMENT_STATUS.md#m51-runnable-stdio-server) and [MCP Inspector documentation](https://github.com/modelcontextprotocol/inspector).

#### Read the dossier in Inspector

Inspector's connection CLI, `mcpdo`, keeps the same server process open for vetting and the subsequent resource read. The subshell below isolates the connection from any Inspector sessions already open.

```bash
(
  mcpdo_ep() {
    npx --yes --package=@modelcontextprotocol/inspector@2.17.0 mcpdo "$@"
  }
  eval "$(mcpdo_ep private)"
  trap 'mcpdo_ep daemon stop >/dev/null' EXIT
  mcpdo_ep --connection ep-fixture connect --transport stdio -- \
    "$PWD/.venv/bin/ep-mcp" --ep-mode fixture --archive-mode fixture
  dossier_uri=$(
    mcpdo_ep --format json --connection ep-fixture tools/call vet_ep_candidate \
      --tool-args-json '{"candidate_id":"SIM-001"}' |
      python3 -c 'import json, sys; print(json.load(sys.stdin)["structuredContent"]["details"]["uri"])'
  )
  mcpdo_ep --format json --connection ep-fixture resources/read "$dossier_uri"
  mcpdo_ep disconnect ep-fixture
)
```

The [Inspector acceptance record](docs/DEVELOPMENT_STATUS.md#inspector-acceptance-test) includes the observed tool results, invalid-input errors, and shutdown evidence.
