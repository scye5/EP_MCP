# Configuration

A trusted local MCP client starts one dedicated stdio process. Command-line flags take precedence over their matching environment settings. The launcher supplies environment settings directly to the process. The default requires no account, network connection or configuration file.

| EP mode | Candidate source | Default archive mode |
| --- | --- | --- |
| `fixture` | Bundled synthetic cases | `fixture` |
| `offline` | Processed JSON export | `offline` |
| `live` | One authorized TDIC snapshot with optional offline fallback | `offline` |

Archive `fixture` replays synthetic evidence. Archive `offline` reports disconnected providers as unavailable. Archive `live` enables real public archive queries with `offline` or `live` EP mode. A live archive request can send candidate coordinates, names and query windows to third parties. Use a trusted export and client approved for that data. [Data sources](data_sources.md) · [Security and access](../SECURITY.md)

## Credential-free examples

Run these from the checkout. To use the second command with real data, replace the bundled synthetic example path with an authorized export of the same structure.

```sh
uv run --frozen ep-mcp --ep-mode fixture --archive-mode fixture
uv run --frozen ep-mcp --ep-mode offline --archive-mode offline \
  --offline-record-path "$PWD/src/ep_mcp/adapters/data/synthetic_export.json"
```

Archive mode `offline` disables archive queries and returns `unavailable`. Use `--ep-mode offline --archive-mode fixture` to combine a local EP export with synthetic archive replay. Only archive mode `live` opens real archive clients.

Add `--archive-mode live --archive-timeout 30 --archive-concurrency 8` when joint processing and transmission to public archives are authorized. For reproducible runs, record the mode, export revision and retrieval date, local policy version, arguments and result digest.

## Settings

| Flag | Environment | Default or scope |
| --- | --- | --- |
| `--ep-mode` | `EP_PROVIDER_MODE` | `fixture` |
| `--archive-mode` | `EP_ARCHIVE_MODE` | `fixture` for fixture EP, `offline` otherwise |
| `--offline-record-path` | `EP_OFFLINE_RECORD_PATH` | Required for offline EP. Optional fallback in live EP |
| `--archive-timeout` | `EP_ARCHIVE_TIMEOUT` | 30 seconds per archive operation including queue time, up to 120 |
| `--archive-concurrency` | `EP_ARCHIVE_CONCURRENCY` | 8 concurrent archive operations per process, allowed range 1–32 |
| `--scientific-defaults` | | Bundled versioned metadata policy. Use a local YAML policy only when authorized |
| `--ep-start-time`, `--ep-end-time` | `EP_LIVE_START_TIME`, `EP_LIVE_END_TIME` | Required in live EP mode |
| `--ep-ra`, `--ep-dec`, `--ep-radius-deg` | | Optional live cone, supplied together in FK5 J2000 degrees |
| `--ep-timeout` | `EP_LIVE_TIMEOUT` | 25 seconds per TDIC request including permitted retry, up to 120 |

Live windows use timezone-aware ISO 8601 whole seconds and span at most three days. TDIC selects observations strictly between the bounds and the latest version per observation and CMOS. A trusted local launcher can inject `EP_TDIC_TOKEN` and, when known, `EP_TDIC_TOKEN_EXPIRES_AT` into the dedicated process. Keep both out of shared client configuration and use the local injection flow in the security guide. Launch `ep-mcp --ep-mode live --archive-mode offline` with the explicit authorized window. Read `ep://capabilities` for effective access and restart the dedicated process to change the window or credential. [Security and access](../SECURITY.md)
