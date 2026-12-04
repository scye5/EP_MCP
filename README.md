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
| `live` | `offline` (default for live EP) | Authenticate to TDIC and load one candidate snapshot from an explicit observation window |
| `live` | `live` | Load the TDIC snapshot and query existing public archive adapters |

Set `EP_PROVIDER_MODE`, `EP_OFFLINE_RECORD_PATH`, and `EP_ARCHIVE_MODE` in the server process environment or use the corresponding flags. Supply a processed EP export that the client is authorized to access, since results can include source fields. [Bundled JSON export format](src/ep_mcp/adapters/data/synthetic_export.json)

```bash
uv run ep-mcp --ep-mode offline --offline-record-path /path/to/export.json
uv run ep-mcp --ep-mode offline --offline-record-path /path/to/export.json \
  --archive-mode live --archive-timeout 30 --archive-concurrency 8
```

`--archive-timeout` (`EP_ARCHIVE_TIMEOUT`) bounds each archive operation, including time queued for a concurrency slot. `--archive-concurrency` (`EP_ARCHIVE_CONCURRENCY`) bounds concurrent archive operations in the process. Display all options with `ep-mcp --help`.

### Authorized live EP mode

Provide a pre-issued token in the server process environment as `EP_TDIC_TOKEN`, and set `EP_LIVE_START_TIME` and `EP_LIVE_END_TIME` to an authorized observation interval. Use timezone-aware ISO 8601 timestamps at whole seconds, with a positive interval of at most three days. The equivalent CLI flags are `--ep-start-time` and `--ep-end-time`. To narrow the query spatially, supply `--ep-ra`, `--ep-dec`, and `--ep-radius-deg` together in FK5 J2000 degrees. `--ep-timeout` or `EP_LIVE_TIMEOUT` sets the per-request budget, which defaults to 25 seconds.

```bash
uv run ep-mcp --ep-mode live --archive-mode offline
```

The server validates the token with TDIC and loads a snapshot for one stdio connection. TDIC filters strictly by UTC observation start, excludes both endpoints, and selects the latest available telemetry version per observation and CMOS. `list_ep_candidates` pages the snapshot, and `get_ep_candidate` looks up the stable decimal candidate identifier from EP `id`. For a known token expiry, inject the timezone-aware value as `EP_TDIC_TOKEN_EXPIRES_AT`. Discover live status through the `ep://capabilities` resource. When live access fails, candidate tools use a supplied `--offline-record-path` or an empty local snapshot. Restart the dedicated process to select a new window or apply a renewed token. External archive queries require a separate opt-in and can send candidate positions or event names to the configured archives. [Local credential and access policy](SECURITY.md)

Inside the Python provider’s async context, use these operations for candidate products.

- `list_so_product_references(candidate_id)` reports SO page, image, light-curve, spectrum, review-history and TA JSON links from the snapshot, including missing references. The existing `lc_url` remains distinct from `light_curve_url`. MCP candidate details and dossiers expose quick-look and TA JSON URLs for inspection by clients with appropriate upstream access. The server leaves access unverified and never opens these links.
- The separate Python-only `list_science_products(ScienceProductQuery(...))` lists a page of level-3 image, curve or spectrum file metadata. Pass an inventory-issued product ID to `await get_science_product_metadata(candidate_id, product_id)` or `await get_science_product_content(candidate_id, product_id)`. The WXT file must match the SO observation, CMOS and selection revision. The content operation verifies the media type and file signature, checks archive size and MD5 when supplied, and returns the bytes separately from its status and provenance record. The default Python provider response budget is 8 MB per request.
- `get_observation_versions(obs_id, detnam)` and `list_light_curve_products(LightCurveQuery(...))` remain available for version navigation and light-curve inventory. [Field meanings, access limits and probe results](docs/API_VERIFICATION.md#m521-authenticated-wxt-so-discovery-and-science-products)

Run the opt-in checks with an authorized token and a window containing detections. Set `EP_LIVE_EXPECTED_ID` for the WXT observation and preview-reference checks. To exercise the separate Python controlled file retrieval, also set `EP_LIVE_WXT_PRODUCT_TYPE` to an authorized selection such as `LC`, `IMG` or `PHA` with an entry inside the byte budget. The independent light-curve inventory test uses `EP_LIVE_LC_INSTRUMENT`, `EP_LIVE_LC_OBS_ID`, `EP_LIVE_LC_DETNAM` and `EP_LIVE_LC_VERSION`.

```bash
EP_TDIC_LIVE=1 uv run pytest -q -rs tests/integration/test_live_ep_api.py
```

### MCP tools

| Tool | Example arguments in fixture mode |
| --- | --- |
| `list_ep_candidates` | `{"limit": 2}` |
| `get_ep_candidate` | `{"candidate_id": "SIM-001"}` |
| `validate_ep_measurements` | `{"candidate_id": "SIM-001"}` |
| `search_catalog_counterparts` | `{"candidate_id": "SIM-001"}` |
| `search_xray_counterparts` | `{"position": {"ra_deg": 2, "dec_deg": -4, "frame": "FK5_J2000"}, "radius_arcsec": 90}` |
| `get_historical_xray_constraints` | `{"position": {"ra_deg": 2, "dec_deg": -4, "frame": "FK5_J2000"}, "radius_arcsec": 90}` |
| `search_gcn_context` | `{"name": "SIM-001"}` |
| `assess_stellar_flare` | `{"candidate_id": "SIM-001", "counterpart_id": "SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `assess_agn` | `{"candidate_id": "SIM-001", "counterpart_id": "SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `vet_ep_candidate` | `{"candidate_id": "SIM-001"}` |

Use `tools/list` for the input and output schemas. Candidate listing filters local observation timestamps with an optional `window` and returns its next local `cursor`. Catalogue search and vetting also accept a normalized `observation` or a `position`. With a position, provide a matching-frame `search` with `radius_override_arcsec` and a `rationale`. The maximum cone radius, including search padding, is 3,600 arcseconds. Use the identifiers returned in `alternatives` for stellar or AGN assessment. The assessment tools can reuse the `details.snapshot_id` from vetting in the same connection.

Inspect `structuredContent.status` for `ok`, `empty`, `partial`, `unavailable`, `invalid_input` or `error`. Provider outcomes retain warnings, coverage and continuation information. The current GCN tool searches Circulars by text or submission window. Historical point limits apply at the query centre. A ROSMASTER pointing carries its own coverage status.

`validate_ep_measurements` returns a separate validation report resource at `details.uri` with `result.report_sha256` for its canonical bytes. It combines metadata, product-reference, cross-product and access findings. The default uses local evidence. Set `check_availability` to `true` for optional anonymous HEAD checks. [Unified EP report](docs/scientific_validation/M6.1_VALIDATION_REPORT.md)

### Investigate a candidate end to end

Call `vet_ep_candidate` with `{"candidate_id":"SIM-001"}` to reproduce the bundled example. One call retrieves the normalized EP observation, searches SIMBAD, NED and Gaia, ranks the returned positional alternatives, collects GCN Circulars and historical X-ray evidence, and assesses stellar-flare and AGN hypotheses. The response includes a concise triage summary, UTC workflow start, elapsed seconds, and archive outcomes. Read the full dossier from its `details.uri` in the same connection. [Example synthetic dossier](docs/examples/sim-001-dossier.json)

Use `search` to apply an attributed radius or padding, `background` to supply an explicit local density estimate, and `gcn` to supply a Circulars keyword or submission window. To investigate historical point evidence at one explicitly selected alternative, pass its returned identifier as `history_counterpart_id`. A distinct position receives the existing HiLIGT and native eROSITA point queries. A position coinciding with the candidate centre reuses the centre results. Counterpart-position evidence remains separate from candidate-centre variability comparisons.

An existing candidate with missing or quarantined spatial inputs still yields a dossier. Spatial operations carry a reason when skipped, and GCN context can still run independently. If only the localization uncertainty is missing, supply an attributed radius to enable a cone search. Missing observation time, flux, band or absorption information can limit scoring and interpretation even when the archive calls succeed.

The resource stores canonical JSON with sorted object keys. `result.dossier_sha256` is computed over the exact resource bytes. Repeated fixture calls with the same candidate and options produce identical scientific JSON. The workflow timer and MCP request and resource IDs live in the response envelope. Live dossiers retain actual retrieval timestamps and provider provenance, so a new archive fetch can produce a different digest. Large tool results use the same resource mechanism. References expire when the process exits or evicts them. The server retains up to 16 results with a 16 MiB total budget and an 8 MiB per-result limit.

For opt-in live end-to-end verification, provide the authorized TDIC environment variables, including `EP_LIVE_EXPECTED_ID` for a localized detection approved for queries to the public archives. This check invokes the real stdio server in live EP and live archive modes.

```bash
EP_TDIC_E2E_LIVE=1 uv run pytest -q -rs tests/integration/test_candidate_investigation_live.py
```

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
