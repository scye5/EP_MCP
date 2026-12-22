# Install and connect EP MCP

> [!NOTE]
> You can also give your local agent the repository URL and ask it to follow this guide.

Run these commands from the repository root, which contains `pyproject.toml` and `uv.lock`. The first install needs access to the package index or an existing uv cache. The installed executable is `.venv/bin/ep-mcp` on Linux and macOS and `.venv\Scripts\ep-mcp.exe` on Windows. [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

## Streamable HTTP testing

Start the synthetic fixture service and configure a Streamable HTTP MCP client on the same host with `http://127.0.0.1:8765/mcp`.

```sh
uv run --frozen ep-mcp --transport streamable-http --http-port 8765 --ep-mode fixture --archive-mode fixture
```

The default transport remains `stdio`. The HTTP listener binds to loopback and maintains separate result storage for each session, with client termination and idle expiration. Stop the service with Ctrl+C. Public cluster hosting requires verified hosting permissions, an HTTPS gateway and client authentication.

To test public archive integration, use the explicitly synthetic offline EP export and select live archives while retaining fixture EP coverage, products and observations. The public archive results retain their actual provider provenance and status.

```sh
uv run --frozen ep-mcp --transport streamable-http --ep-mode offline \
  --offline-record-path src/ep_mcp/adapters/data/synthetic_export.json \
  --archive-mode live --ep-coverage-mode fixture --ep-product-mode fixture \
  --ep-observation-mode fixture
```

## Docker deployment

Build a Linux image from the repository root using Python 3.12 and the locked dependencies. The image excludes local EP exports, test artifacts and credentials.

```sh
docker build -t ep-mcp:0.1.0b2 .
docker run --rm -p 127.0.0.1:8765:8765 ep-mcp:0.1.0b2
```

The default container command serves fixture MCP at `http://127.0.0.1:8765/mcp`. For public archives, run `docker run --rm -p 127.0.0.1:8765:8765 ep-mcp:0.1.0b2 --transport streamable-http --http-public-archives`. For stdio, run `docker run --rm -i ep-mcp:0.1.0b2 --transport stdio --ep-mode fixture`.

The container listens on all interfaces in its own network namespace; the example restricts the host port to loopback. The native process defaults to loopback. Use `--http-bind-host` or `EP_HTTP_BIND_HOST` to set the listener. Configure the exact trusted proxy origin, supply credentials at runtime, and mount real offline exports read-only.

Transfer the image with `docker save -o ep-mcp-0.1.0b2.tar ep-mcp:0.1.0b2` and import it with `docker load -i ep-mcp-0.1.0b2.tar`. Cluster OCI runtime and routing availability depend on platform configuration.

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

Read `ep://capabilities` and confirm that EP mode is `offline` and archive mode is `live`. The snapshot investigation examples use HD 14784 (`3181374`). The results show an example of a completed live investigation. Archive contents and availability can change. [Tools and resources](docs/tools_reference.md)

For the live EP queries in the table, append these arguments to the server command and reconnect. Authorized calls also require an eligible credential in the server process environment variable `EP_TDIC_TOKEN`.

~~~text
--ep-product-mode live --ep-coverage-mode live --ep-observation-mode live --ep-candidate-discovery-live
~~~

The public FXT examples use FRB 20190520B. Pass the ObsID as a string. Coordinates and times come from the light curve FITS header, with ICRS coordinates for the coverage query. The four windows belong to one observation. The same detector and version also returned level 3 IMG, ARF and RMF and level 2 PDS references. [FXT sample](docs/examples/fxt_cand.json)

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
| `get_data_inventory` | `{"target_name":"EP241101a"}` | Lists accessible product metadata by name or ObsID without downloading files. See the inventory guide below. |
| `get_data_product_reference` | `{"instrument":"FXT","obs_id":"06800001704","level":3,"detnam":"FXTA","version":"01","product_type":"LC"}` | `ok`, HTTP 200. One light curve with `result.manifest.items[0].download_url`. The download returned HTTP 200 and 89,280 bytes. |
| `check_ep_coverage` | `{"instrument":"FXT","ra_deg":240.51778435664144,"dec_deg":-11.28814766792375,"start_time":"2026-08-14T10:30:22.890Z","end_time":"2026-08-14T11:17:01.844Z"}` | `ok`, `covered`. One distinct ObsID, four windows, 2798.954 s of combined wall time. |
| `search_fxt_observations` | `{"position":{"ra_deg":240.5177917,"dec_deg":-11.2881441,"frame":"FK5_J2000"},"window":{"start":"2026-08-14T10:30:22.890Z","end":"2026-08-14T11:17:01.844Z"}}` | `ok`. Recovered `06800001704`, with versions `01` and `02` for both FXTA and FXTB. `result_complete=true`. |
| `get_ep_observation` | `{"so_id":3181276}` | Without a credential, returns `unavailable / missing_credential`. SO detail requires TDIC. The authorized response fields await verification. |
| `list_ep_transient_candidates` | `{"start":"2026-11-26T21:50:00Z","end":"2026-11-26T22:10:00Z","cone":{"center":{"ra_deg":35.546,"dec_deg":-0.629,"frame":"FK5_J2000"},"radius":0.1,"unit":"deg"}}` | EP261126a. Without a local TDIC credential the tool returns `unavailable` before sending a candidate query. A direct anonymous API request returned HTTP 403. |
| `search_ep_alerts` | `{"window":{"start":"2025-08-02T10:20:00Z","end":"2025-08-02T11:10:00Z"},"cone":{"center":{"ra_deg":303.321,"dec_deg":24.814,"frame":"FK5_J2000"},"radius":0.1,"unit":"deg"}}` | EP250802a. Registered tool returns `unavailable`, `result.status=unsupported`, and `items=null`. Swagger has no documented native alert search. |
| `get_ep_alerts` | `{"obs_id":"06800000790"}` | WXT ObsID of EP250802a. Use `--ep-alerts-live` for public GCN Circular and ATel lookups. The native TDIC FXT source reports `unsupported`. |
| `get_ep_observation_plan` | — | Unregistered. No MCP arguments are available. The Swagger coverage endpoint rejected `mode=planned` with HTTP 422. |

Use this position input for both X-ray lookup tools.

```json
{"position":{"ra_deg":35.879,"dec_deg":22.452,"frame":"FK5_J2000"},"radius_arcsec":210}
```

**Measurement bands and missing fields.** The candidates in the tutorial snapshot have measurement bands within an overall range of 0.1–6.0 keV. Each flux measurement has its own band, given by the corresponding data and metadata. The snapshot omits individual measurement bands, so the bundled configuration applies the 0.1–6.0 keV WXT default and labels it `inferred`. Check the actual measurement bands before comparing fluxes quantitatively. Optional fields may be absent. Missing flux limits flux comparisons, for example, while supplied coordinates and a search radius still allow archive searches. A `partial` measurement report describes the scope of `validate_ep_measurements`. The archive investigation reports its own status.

Read `details.uri` in the same MCP connection to inspect the full report and its provenance. Check each archive's status and `query_complete` in `provider_outcomes`. A completed query can return `empty`, as the GCN query did in this example.

### Browse products by target name or ObsID

Call `get_data_inventory` with one of the following inputs. The tool supplies the level, detector, version and product type selectors.

- Use `{"target_name":"EP241101a"}` to look up the two linked observations.
- Use `{"obs_id":"06800000197"}` to inspect one observation. Pass the 11-digit ObsID as a string to preserve leading zeros.

Check `result.obs_ids` for matched observations, then read `result.tables`. Each table groups files by ObsID, instrument, detector and version. Display its `markdown` field for the **type, level, filename and size** columns, or read `rows` for full filenames and numeric byte counts. A missing byte count is null in the row.

Each call checks up to eight selector combinations. If `result.next_offset` is 8, continue with `{"target_name":"EP241101a","offset":8}`. Use each returned offset until it is null. If an individual selection has `manifest.page.has_more`, call `get_data_product_reference` with that selection and pass `manifest.page.next_cursor` as `cursor` to read the remaining files for it.

The default fixture includes two observation associations for EP241101a and no corresponding product manifests, so it returns two ObsIDs and no tables. For online manifests, start the server with `--ep-product-mode live` and reconnect. Other names depend on aliases in the candidate snapshot. If `obs_ids` is empty, try a known ObsID. Check `result.scope` and `result.selections` for version coverage and lookup status before interpreting an empty table.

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
