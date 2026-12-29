# Configuration

For hosted HTTPS, see [authorization and session modes](private-https.md). Anonymous sessions can query public archives. Personal sessions start in live EP mode with an optional WXT snapshot window. The launch settings below apply to local users and operators.

In live archive mode, spatial vetting includes AllWISE as supplemental evidence in dossier.allwise. Its records do not determine associations or AGN identity. For ROSAT 2RXS, NADC supplies count rates and VizieR supplies energy fluxes. Matched rows retain the native FK5 J2000 to ICRS transformation and both sources. Conflicts fall back to VizieR. Counts alone remain partial when the supplement fails.

Live archive operations and AllWISE share concurrent identical requests within one server instance. Completed results retain their original provenance for `EP_ARCHIVE_CACHE_SECONDS` (default 300, range 0–3600). Zero disables reuse after completion. Each operation holds up to 32 entries and 4 MB of serialized data. Service failures are not cached. A validated nonempty AllWISE response retains its completeness warning.

In live archive mode, `search_archive_evidence` accepts a position and one dataset. Use `rosat_2rxs`, `allwise` or `alerts` with radius_arcsec. Alerts also require a time window. Use `hiligt` without a radius for cached leads only. NADC receives the position and applicable radius and time window. Set `EP_NADC_FIRST=false` to bypass it. Empty or failed responses trigger direct queries. Check route, status and warnings. Direct AllWISE uses IRSA TAP. The alert fallback returns the first GCN submission-time page without a spatial filter or ATel. Use get_historical_xray_constraints for formal limits.

With `--archive-mode live`, SIMBAD and NED cone searches first send coordinates, radius and catalogue name to [NADC MCP](https://nadc.china-vo.org/ai/mcp). Set `EP_NADC_FIRST=false` in the launcher and restart to use direct queries only. Offline and fixture archive modes skip NADC. Offline EP records can still be used with live archives.

Set `EP_NADC_PUBLIC_DNS=true` in the server process to resolve the NADC HTTPS hostname through the configured DNS resolver using `dig` (required on PATH). Each NADC MCP session resolves a public IPv4 address and retains the original HTTPS hostname, SNI and certificate verification. The option affects only NADC requests and uses direct HTTPS connectivity without modifying system DNS or hosts files. Default resolution uses the operating system.

For alerts, explicitly set `alert_from` to `atel` or `gcn_circular` with a bounded UTC window. The ATel selector returns only ATel records from NADC. Successful empty responses describe the queried scope; archive completeness is unknown. Failed ATel requests return unavailable, since the direct GCN fallback cannot satisfy an ATel query.

For an authorized managed HTTPS proxy, set `EP_HTTP_TRUSTED_PROXY_ORIGINS=https://science.china-vo.org` or pass `--http-trusted-proxy-origin https://science.china-vo.org`. Repeat the flag or separate environment entries with commas for multiple origins. Each exact HTTPS origin adds the matching Host authority and Origin to the HTTP transport validation. The server continues to bind to loopback, and default validation remains local-only when no proxy origin is configured. The proxy is responsible for HTTPS and client authentication.

To serve an authorized real processed EP export privately over Streamable HTTP, use `--http-allow-real-offline-export --ep-mode offline --offline-record-path PATH --archive-mode live`. Configure `EP_HTTP_ACCESS_TOKEN` as a randomly generated URL-safe secret of at least 32 characters in the server's process environment. Each HTTP request must include the matching `X-EP-MCP-Access-Token` header, including session initialization and resource reads. Supply the header through a client secret environment variable, not a repository file. Coverage and product providers may use public live endpoints; EP observation access must remain offline. The server does not use TDIC credentials in this mode. Use a permitted HTTPS route and an export authorized for the intended clients and public archive queries.

Launch `ep-mcp --transport streamable-http --http-public-archives` for a credential-free archive endpoint. Defaults are an empty offline EP inventory, live public archives, public coverage, product manifests and WXT version navigation. Supply coordinates or an authorized normalized observation in a scientific tool call. This profile rejects local exports and does not consume TDIC credentials.

For a private owner-authorized live EP endpoint, launch `ep-mcp --transport streamable-http --http-allow-live-ep --ep-mode live --archive-mode live` with an explicit TDIC observation window and inject both `EP_HTTP_ACCESS_TOKEN` and `EP_TDIC_TOKEN`. Each authorized session opens its own provider context and result store using the service owner's credential. Both private profiles accept the matching standard `Authorization: Bearer` header or `X-EP-MCP-Access-Token`. The managed SCOW proxy has independent session authentication; a publicly accessible service URL requires a separate authorized HTTPS route.

The server calls `query_counterpart_candidates` separately for each catalogue. Empty, incomplete, invalid or failed responses trigger direct lookup. The NADC timeout is one third of the archive deadline, capped at 15 seconds. Check endpoint, evidence and warnings for routing. Returned coordinates are assumed to be ICRS and marked accordingly.

A trusted local MCP client starts one dedicated stdio process. Command-line flags take precedence over their matching environment settings. The launcher supplies environment settings directly to the process. Live archives require network access.

Local EP access defaults to `offline`. Docker and HTTP default to `live` archives. Local stdio defaults to `offline` archives. Without a real export there is no local snapshot. Live queries may send names, coordinates and times to external providers. Select `--archive-mode offline` when archive queries are not authorized. See [session controls](private-https.md).

Add `--archive-mode live --archive-timeout 30 --archive-concurrency 8` when joint processing and transmission to public archives are authorized. For reproducible runs, record the mode, export revision and retrieval date, local policy version, arguments and result digest.

## Public EP coverage

`check_ep_coverage` has its own data-source switch. To use the documented anonymous JSON API, configure the MCP launcher with:

```sh
uv run --frozen ep-mcp --ep-coverage-mode live
```

Coverage mode defaults to the configured archive mode. Use `--ep-coverage-mode offline --ep-coverage-export-path PATH` to replay captured pages. Set the export's `synthetic` flag according to its data, retain its capture timestamp, and record each original query and response page. An uncaptured query or cursor returns `not_captured`. [Tool arguments and result fields](tools_reference.md#public-ep-coverage)

Opt in to live integration checks with `EP_COVERAGE_LIVE=1 uv run pytest -s tests/integration/test_ep_coverage_mcp.py -k live_anonymous`. The tests print the operation, instrument, reported access scope and coverage status.

## Public EP product manifests

Launch `uv run --frozen ep-mcp --ep-product-mode live` to enable anonymous manifest metadata for both `get_ep_products` (`manifest`) and the optional `product_manifest` input of `validate_ep_measurements`. Product mode defaults to archive mode and is independent of candidate access. Use `--ep-product-mode offline --ep-product-export-path PATH` to replay exact public pages from a capture. Uncaptured selectors or cursors return `not_captured`. [Synthetic capture format](../src/ep_mcp/adapters/data/synthetic_manifests.json)

Opt in to a live check with `EP_PRODUCT_LIVE=1 uv run pytest -s tests/integration/test_ep_manifest_mcp.py -k live_anonymous`.

## FXT search and WXT observation navigation

Launch with `--ep-observation-mode live` for FXT notebook searches and WXT version navigation. FXT notebook searches require an API-eligible local TDIC credential (use `ep-mcp login` and `--tdic-session` for stdio) with `FXT_ACCESS` or `FXT_VIEW`. They work independently of the WXT candidate snapshot. WXT version navigation uses anonymous access. Use `--ep-coverage-mode live` to enable anonymous time-filtered FXT coverage.

Observation mode defaults to EP mode. In offline mode, use `--ep-observation-export-path PATH` for exact captured FXT selectors and WXT ObsID/detector pairs. Use only captures you are authorized to access. [Synthetic capture format](../src/ep_mcp/adapters/data/synthetic_observations.json)

Opt in to the public coverage and navigation tests with `EP_OBSERVATION_LIVE=1 uv run pytest -s tests/integration/test_ep_observations_mcp.py -k live_public`.

For authorized checks, use `EP_FXT_LIVE=1 uv run pytest -s tests/integration/test_ep_observations_mcp.py -k live_authorized`. Supply the credential through the local injection flow and provide permitted selectors through `EP_FXT_TEST_RA_DEG` and `EP_FXT_TEST_DEC_DEG`, or `EP_FXT_TEST_SOURCE_ID`.

## Authorized WXT candidate discovery

Launch with `--ep-candidate-discovery-live` to use `list_ep_transient_candidates` with a local API-eligible TDIC credential (use `ep-mcp login` and `--tdic-session` for stdio) that has `WXT_ACCESS` or `TA_TOOLS`. The request supplies the query window. This option supports discovery without a startup snapshot. With `--ep-mode live`, discovery is also enabled and uses the existing authorized connection when available. [Security and local token injection](../SECURITY.md)

Opt in to checks for the published WXT transient EP250802a with `EP_CANDIDATE_DISCOVERY_VERIFY_LIVE=1 uv run pytest -s tests/integration/test_ep_candidate_discovery_live.py`. The anonymous check verifies the live access boundary. An authorized token is required for the check that reads candidate rows.

## Settings

| Flag | Environment | Default or scope |
| --- | --- | --- |
| `--ep-mode` | `EP_PROVIDER_MODE` | `offline` |
| `--archive-mode` | `EP_ARCHIVE_MODE` | Docker/HTTP `live`, stdio `offline` |
| `--ep-coverage-mode` | `EP_COVERAGE_MODE` | Defaults to archive mode, independent of candidate access |
| `--ep-coverage-export-path` | `EP_COVERAGE_EXPORT_PATH` | Optional JSON capture for offline coverage |
| `--ep-product-mode` | `EP_PRODUCT_MODE` | Defaults to archive mode, independent of candidate access |
| `--ep-product-export-path` | `EP_PRODUCT_EXPORT_PATH` | Optional JSON capture for offline public manifest replay |
| `--ep-observation-mode` | `EP_OBSERVATION_MODE` | Defaults to EP mode. Controls FXT notebook search and WXT version navigation |
| `--ep-observation-export-path` | `EP_OBSERVATION_EXPORT_PATH` | Optional JSON capture for offline observation replay |
| `--ep-candidate-discovery-live` | | Enable authorized per-request WXT discovery without a startup candidate snapshot |
| `--offline-record-path` | `EP_OFFLINE_RECORD_PATH` | Local snapshot path. Public archive sessions use no local export |
| `--archive-timeout` | `EP_ARCHIVE_TIMEOUT` | 30 seconds per archive operation including queue time, up to 120 |
| `--archive-concurrency` | `EP_ARCHIVE_CONCURRENCY` | 8 concurrent archive operations per process, allowed range 1–32 |
| `--scientific-defaults` | | Bundled versioned metadata policy. Use a local YAML policy only when authorized |
| `--ep-start-time`, `--ep-end-time` | `EP_LIVE_START_TIME`, `EP_LIVE_END_TIME` | Required for local live EP startup. Optional for personal HTTPS |
| `--ep-ra`, `--ep-dec`, `--ep-radius-deg` | | Optional live cone, supplied together in FK5 J2000 degrees |
| `--ep-timeout` | `EP_LIVE_TIMEOUT` | 25 seconds per TDIC request including permitted retry, up to 120 |

Live windows use timezone-aware ISO 8601 whole seconds and span at most three days. TDIC selects observations strictly between the bounds and the latest version per observation and CMOS. Run `ep-mcp login` in a terminal and enter your TDIC email and API password. Launch `ep-mcp --tdic-session --ep-mode live --archive-mode offline` with the explicit authorized window. Read `ep://capabilities` for effective access and restart the dedicated process to change the window or credential. [Security and access](../SECURITY.md)

### Public WXT Notices capture

Set `--ep-wxt-notices-path /path/wxt.jsonl` or `EP_WXT_NOTICES_PATH`
to a server-local JSONL capture of `gcn.notices.einstein_probe.wxt.alert`
with one original message payload per line. The tool reads this file without
TDIC credentials. Use a read-only mount and the container path with Docker.

`search_ep_alerts` combines an inclusive trigger time window, a celestial cone
on the reported position, and an optional inclusive minimum `image_snr` or
`rate_snr`. Supply the GCN definition with the statistic and use dimensionless
units. A notice with missing position or SNR needed for the query yields a
partial result. The archive scope is the configured snapshot. Each call reads
up to 1 MiB and 1,000 lines of schema v4.1.0, v7.3.0 or v7.4.0.
For known trigger IDs, the [Astro-COLIBRI notice archive](https://www.astro-colibri.science/apidoc)
can supply the original JSON when available. Keep the retrieval URL with the capture.
[NASA GCN Einstein Probe](https://gcn.nasa.gov/missions/einstein-probe)
