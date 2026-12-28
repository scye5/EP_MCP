# MCP tool and resource reference

Use `tools/list` to retrieve the JSON argument and output schemas of the read-only tools.

| Tool                              | Purpose                                                                                         | Example arguments                                                                                                                                                    |
| --------------------------------- | ----------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `check_ep_coverage`               | Check whether a point falls inside archived public FXT or WXT observation geometry              | `{"instrument":"FXT","ra_deg":2,"dec_deg":-4,"start_time":"2026-01-01T00:00:00Z","end_time":"2026-01-01T00:10:00Z"}`                                                 |
| `get_data_product_reference`      | List metadata and supplied content links for one exact public product selection                 | `{"instrument":"WXT","obs_id":"00000000001","level":3,"detnam":"CMOS01","version":"01","product_type":"PHA"}`                                                        |
| `search_fxt_observations`         | Search FXT by position or EP source ID, or use public coverage for a position and a time window | `{"source_id":1}`                                                                                                                                                    |
| `get_ep_observation` | Read authorized WXT SO detail with live candidate discovery enabled, or use ObsID and detector for navigation. | `{"so_id":3181276}` |
| `list_ep_candidates`              | Page processed snapshots and optionally filter by observation time                              | `{"limit":2}`                                                                                                                                                        |
| `list_ep_transient_candidates`    | Query authorized WXT/SY01 detections within a time window and optional cone                     | `{"start":"2025-08-02T00:00:00Z","end":"2025-08-03T00:00:00Z","cone":{"center":{"ra_deg":303.321,"dec_deg":24.814,"frame":"FK5_J2000"},"radius":0.15,"unit":"deg"}}` |
| `search_ep_alerts` | Search a configured public GCN EP/WXT Notices capture by trigger time, cone and minimum SNR. | `{"window":{"start":"2025-08-02T10:20:00Z","end":"2025-08-02T11:10:00Z"}}` |
| `get_ep_alerts` | Search public GCN Circulars and ATels by name or labeled EP identifier, with an optional publication window. | `{"name":"EP250802a","window":{"start":"2025-08-02T00:00:00Z","end":"2025-08-09T00:00:00Z"}}` |
| `get_ep_candidate`                | Retrieve one normalized detection and its provenance                                            | `{"candidate_id":"SIM-001"}`                                                                                                                                         |
| `validate_ep_measurements`        | Validate metadata, product references, TA records and cross-product consistency                 | `{"candidate_id":"SIM-001"}`                                                                                                                                         |
| `search_catalog_counterparts`     | Retrieve and rank SIMBAD, NED and Gaia alternatives                                             | `{"candidate_id":"SIM-001"}`                                                                                                                                         |
| `search_xray_counterparts`        | Search for positional catalogue detections                                                      | `{"position":{"ra_deg":2,"dec_deg":-4,"frame":"FK5_J2000"},"radius_arcsec":90}`                                                                                      |
| `get_historical_xray_constraints` | Retrieve reported X-ray measurements, coverage and point limits                                 | `{"position":{"ra_deg":2,"dec_deg":-4,"frame":"FK5_J2000"},"radius_arcsec":90}`                                                                                      |
| `search_gcn_context`              | Find Circulars by name or submission window                                                     | `{"name":"SIM-001"}`                                                                                                                                                 |
| `assess_stellar_flare`            | Evaluate an explicitly selected counterpart under the stellar-flare hypothesis                  | `{"candidate_id":"SIM-001","counterpart_id":"SIMBAD/synthetic-v1/synthetic-star-a"}`                                                                                 |
| `assess_agn`                      | Evaluate an explicitly selected counterpart under the AGN hypothesis                            | `{"candidate_id":"SIM-001","counterpart_id":"SIMBAD/synthetic-v1/synthetic-star-a"}`                                                                                 |
| `vet_ep_candidate`                | Run the combined investigation and create a dossier                                             | `{"candidate_id":"SIM-001"}`                                                                                                                                         |
| `screen_ep_candidates`            | Demo C: WXT-only soft X-ray screening of EP Galactic transient candidates with Bayesian counterpart matching for XRB-like / CV-like evidence with versioned rules | `{"labels":["XRB-like"],"minimum_score":50,"limit":10}` |

- Candidate listing accepts an optional `window` and returns a local pagination cursor. The input `candidate_id` selects a detection in the active snapshot. The record preserves EP's separate candidate-source, SO, association-source and observation identifiers.
- Catalogue search and candidate vetting accept a candidate ID, normalized `observation`, or position. For a bare position, provide a matching-frame `search` with `radius_override_arcsec` and `rationale`. The maximum cone including padding is 3,600 arcseconds.
- Measurement validation accepts a candidate ID or normalized observation. It validates URLs locally by default. Set `check_availability` to `true` to enable anonymous HEAD checks of eligible references. Supply TA records only when authorized to use them. The detailed report identifies policy defaults, validated, inferred, unresolved, inaccessible, skipped and inconsistent findings.
- Use a returned `alternatives` identifier to select a stellar or AGN assessment target. The assessment tools can reuse a vetting snapshot through its `snapshot_id`. In vetting, an optional `history_counterpart_id` requests separate historical point evidence at a selected alternative.

## Published alert lookup

Enable public requests with `--ep-alerts-live` or `--archive-mode live`. By default, the tool searches both GCN and ATel. Supply `name`, `obs_id`, `so_id`, `id`, or a timezone-qualified `window`. Keep `obs_id` as a string to preserve leading zeros. Multiple identifiers must match the same publication. The inclusive window filters publication time, recorded in `issued_epoch`. An explicitly reported detection time is returned separately in `trigger_epoch`.

The server prefers atelParser for ATel publication downloads when version 1.0.2 is installed in its Python environment. To use a separate installation, set `--atelparser-python` or `EP_ATELPARSER_PYTHON` to the trusted Python interpreter. This mode needs no MySQL database and observes ATel's access restrictions.

Use `{"atel_publication_id":16584}` to read a known ATel directly. This selector defaults to ATel and accepts an optional publication window or target filter. Include `"sources":["atel","gcn"]` and a target selector or window to also search GCN. Searches without an ATel publication number use the public ATel index to discover matching publication numbers.

Each entry in `result.sources` reports its own status, matching publications and, for GCN, any continuation. To continue a GCN search, pass its `next_cursor` as `gcn_cursor` with the same query and `sources: ["gcn"]`. ATel reads up to five in-window hits per query and can return index metadata with `partial` status when publication details are inaccessible. The tool returns one record per publication with its source, link, and available `position`, `pos_err` and significance. Unreported, ambiguous and unsupported prose fields stay null. The explicit `ep_fxt` source reports `unsupported` pending verification of the native endpoint, access scope and response schema.

## Public EP coverage

Supply ICRS RA and Dec in degrees and a half-open time range up to 30 days. Include a timezone on both timestamps. The tool normalizes times to UTC and reports the query frame, source, and provenance. Use `--ep-coverage-mode live` for anonymous EP queries. [Configuration](configuration.md#public-ep-coverage)

- `result.coverage` contains detector windows clipped to the query, with string ObsIDs that preserve leading zeros. An empty match yields `coverage_status: "unknown"`. The archive scope is `public_data`.
- `covered_wall_time_s` is EP's union across all matching windows. It repeats on each page of the same query. `matched_observations` counts distinct ObsIDs across the query. `effective_exposure_s` is null. Coverage establishes geometry only.
- `result_complete` describes geometry in the selected public records. If geometry is missing, EP supplies `missing_geometry_count` and may still return valid windows, with null summary counts and duration. Check `page.has_more` separately. To continue, send `page.next_cursor` as `cursor` with the same query and page size.
- If `result.coverage` is null, check `result.status` for the cause, such as `not_captured`, `access_denied`, `stale_cursor`, `query_too_broad`, or `unavailable`. Restart a stale cursor from the first page. `result.truncated` flags a query or response that exceeded a size limit.

## Public EP product references

`get_data_product_reference` accepts the 11-digit string `obs_id`. Supply `instrument`, `level`, `detnam`, `version`, and `product_type` for an exact match. If a selector is absent, `result.missing_selectors` lists the missing values and `result.detail` explains what to ask for before any archive request. FXT uses `FXTA` or `FXTB`, levels 1 through 3, and an exact HLver for the observation and detector. Preserve leading zeros in the version string. The public manifest cannot enumerate versions by ObsID alone. WXT uses the exact `CMOSnn` detector name and supports level 3. Use a short product code for the selected level, such as FXT level 2 `PDS` for a power spectrum or FXT level 3 `LC` for a light curve. The choices in the guidance describe the API's supported selections. Availability depends on the observation, detector, version, and release.

FXT level 1 includes `EVT` event lists. Level 2 includes power spectra (`PDS`), exposure maps (`EXPO`), images (`IMG`), and their PNG previews. Level 3 includes light curves (`LC`), images (`IMG`), energy spectra (`PHA`), response files, good time intervals, exposure maps, and selected PNG previews.

Read `result.manifest` for the page, reported access scope, and file references. Each reference preserves filename, byte size, MD5 checksum, selection `version`, `archive_version`, and the supplied `content_url`. The absolute `download_url` uses the same EP reference and remains subject to EP authorization. The citation URL is null. The tool reads manifest JSON only. Send `page.next_cursor` as `cursor` with the same selector and page size to continue. Restart from the first page after `stale_cursor`.

Pass the same selector under `product_manifest` in `validate_ep_measurements` to include the page and its provenance in the detailed report. The report checks the selector against the supplied or snapshotted observation. An empty manifest page leaves product availability unresolved. [Product manifest configuration](configuration.md#public-ep-product-manifests)

## FXT search and WXT observation navigation

- For an authorized FXT notebook search, supply either `position` with `ra_deg`, `dec_deg` and `frame`, or a numeric EP `source_id`. The position search accepts `radius_arcsec` from 1 to 300 and defaults to 60. The `limit` counts distinct ObsIDs and defaults to 100. The result preserves the upstream row and ObsID counts and `truncated` flag. The notebook contract has no continuation cursor.
- To search public FXT coverage by position and time, add a timezone-qualified `window` with `start` and `end` up to 30 days apart. The tool returns the same detector windows and cursor as `check_ep_coverage`. The position is a point for this branch and `page_size` and `cursor` control pagination.
- Authorized results carry `pointings`, `source_measurements`, and any `unclassified_records`. An explicit flux value is returned only for an identified source measurement. Any supplied unit is retained. The notebook contract leaves flux units, bands, and statistics unverified. Download-authorization flags describe the archive's download check.
- For WXT version navigation, supply `instrument: "WXT"`, `obs_id`, and `detnam`. The tool returns EP's `latest_version` selection and its links under `navigation`. The navigation scope is `release_unverified`. Full observation metadata remains pending a verified ObsID contract. [Observation access configuration](configuration.md#fxt-search-and-wxt-observation-navigation)

## Authorized WXT candidate discovery

`list_ep_transient_candidates` sends each request to the documented TDIC WXT/SY01 time-and-cone operation. Use timezone-qualified `start` and `end` at whole-second precision. They become UTC, with strict exclusion of both endpoints and a maximum span of three days. The optional `cone` has a coordinate frame and radius unit. EP receives the cone in degrees under the project's FK5 J2000 convention. The table example targets EP250802a. [GCN Circular 41221](https://gcn.nasa.gov/circulars/41221)

Results preserve the native candidate `id`, association `source_id`, separately supplied `so_id`, and string `obs_id`. EP's upstream response is unpaginated. Read `details.uri` for a result that exceeds the MCP inline budget. Authorized discovery reports missing credentials separately from an empty candidate list. Status filtering and public release are pending verified rules. [Discovery configuration](configuration.md#authorized-wxt-candidate-discovery)

## Public ESA archive queries with astroquery

Pass `"backend":"astroquery"` to the tools below to make an explicit, anonymous live request to the ESA Einstein Probe Space Archive (EPSA), including when using a local candidate snapshot. Omitting `backend` uses the existing data source. [Astroquery EPSA documentation](https://docs.astropy.org/projects/astroquery/en/latest/esa/emds/einsteinprobe/einsteinprobe.html)

| Tool | ESA query |
| --- | --- |
| `get_data_inventory` | Exact archive `target_name`, ignoring case, or `obs_id`. Pages contain up to eight rows. Continue with `next_offset` up to offset 100. |
| `get_data_product_reference` | `obs_id`, optional `instrument`, and documented ObsCore types `ARF`, `IMG`, `LC`, `PDS`, `PHA`, and `RMF`. Use EP OpenAPI for exact detector, level and version selection. |
| `get_ep_observation` | `obs_id` and optional `instrument`. SO detail and WXT version navigation use EP OpenAPI. |
| `search_fxt_observations` | `position` and optional `radius_arcsec`. The default radius is 60 arcseconds and the cone uses product center coordinates. The default limit is 25 rows and the maximum is 100. EP source IDs and time-window coverage use EP OpenAPI. |

EPSA results carry `items`, native field `units`, truncation and provenance under the `esa_public_product_metadata` scope. `items[].access_url` carries an ESA HTTPS reference when supplied. A successful empty response describes the selected archive query. The tools retrieve metadata only.

## Demo C: Galactic transient candidate screening

`screen_ep_candidates` runs the Demo C pipeline: Bayesian counterpart matching (quadrature sigma, local density, P_chance, LR, P_id), evidence features F00-F12, then versioned YAML rules (`src/ep_mcp/services/data/demo_c_rules.yaml`, v0.2) producing labels (`XRB-like`, `CV-like`, `ambiguous-type`, `insufficient`, `known-XRB`, `known-CV`, `excluded-AGN`, `excluded-flare`), tiers, evidence lines and missing-evidence records, ranked by `rank_score`. Rule version 0.2 fires S1-S3 only when the crossmatch decision is `reliable_unique`; any other decision forces `insufficient`. See the Chinese design note [Demo C](demo_c-cn.md).

- All arguments are optional: `candidate_ids` (up to 100), `labels`, `minimum_score`, `limit` (1-100). Without `candidate_ids` the tool runs the bundled synthetic evaluation dataset `demo-c-evaluation-v1` (30 cases).
- `result` is a ranked table (`rows` with `rank`, `candidate_id`, `label`, `tier`, `score`, `completeness`, `rank_score`, `key_evidence`, `reverse_evidence`, `missing_count`, `recommended_action`, `matched_entry_id`) plus `label_counts` and `warnings`.
- Per-source dossiers (features, matches, evidence records, missing records, verdict reasons, crossmatch assumptions) are stored behind `details.uri` as a `ScreeningResult` JSON (`report` plus one `ScreeningDossier` per source).
- The bundled dataset is synthetic (`synthetic: true`) and is not live EP data. Real-data use requires replacing `ScreeningRepository` on the server and wiring AllWISE, LAMOST, VSX and optical time-domain queries. Thresholds and weights are a v0.1 starting point awaiting expert calibration (rule 0.2 adds only the match-quality gate).

## Results and resources

Read `structuredContent.status` for `ok`, `empty`, `partial`, `unavailable`, `invalid_input` or `error`. Inspect individual provider outcomes for coverage, warnings and continuation. A partial result can still contain scientific evidence.

Read `ep://capabilities` for candidate source, local snapshot availability and optional live access status. Read detailed JSON at the returned `details.uri` in the same connection. `result.report_sha256` and `result.dossier_sha256` cover the exact report and dossier resource bytes, respectively. The result store keeps up to 16 results, at most 16 MiB total and 8 MiB per result. Its contents expire on eviction or connection shutdown. [Scientific workflow](scientific_workflow.md)

### Consolidated tools

Tool discovery advertises get_ep_products (inventory, manifest, metadata,
processed), get_ep_ta_reviews (history, latest), and search_ep_fxt
(observations, measurements). Supply an action and a query object containing
the existing operation parameters. Existing tool names remain callable.
Each action retains its original permissions, pagination and result shape.
