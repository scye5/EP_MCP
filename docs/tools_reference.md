# MCP tool and resource reference

The server exposes ten read-only tools. Use `tools/list` to retrieve their authoritative JSON argument and output schemas. The examples use bundled synthetic cases.

| Tool | Purpose | Fixture arguments |
| --- | --- | --- |
| `list_ep_candidates` | Page processed snapshots and optionally filter by observation time | `{"limit":2}` |
| `get_ep_candidate` | Retrieve one normalized detection and its provenance | `{"candidate_id":"SIM-001"}` |
| `validate_ep_measurements` | Validate metadata, product references, TA records and cross-product consistency | `{"candidate_id":"SIM-001"}` |
| `search_catalog_counterparts` | Retrieve and rank SIMBAD, NED and Gaia alternatives | `{"candidate_id":"SIM-001"}` |
| `search_xray_counterparts` | Search for positional catalogue detections | `{"position":{"ra_deg":2,"dec_deg":-4,"frame":"FK5_J2000"},"radius_arcsec":90}` |
| `get_historical_xray_constraints` | Retrieve reported X-ray measurements, coverage and point limits | `{"position":{"ra_deg":2,"dec_deg":-4,"frame":"FK5_J2000"},"radius_arcsec":90}` |
| `search_gcn_context` | Find Circulars by name or submission window | `{"name":"SIM-001"}` |
| `assess_stellar_flare` | Evaluate an explicitly selected counterpart under the stellar-flare hypothesis | `{"candidate_id":"SIM-001","counterpart_id":"SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `assess_agn` | Evaluate an explicitly selected counterpart under the AGN hypothesis | `{"candidate_id":"SIM-001","counterpart_id":"SIMBAD/synthetic-v1/synthetic-star-a"}` |
| `vet_ep_candidate` | Run the combined investigation and create a dossier | `{"candidate_id":"SIM-001"}` |

- Candidate listing accepts an optional `window` and returns a local pagination cursor. The input `candidate_id` selects a detection in the active snapshot. The record preserves EP's separate candidate-source, SO, association-source and observation identifiers.
- Catalogue search and candidate vetting accept a candidate ID, normalized `observation`, or position. For a bare position, provide a matching-frame `search` with `radius_override_arcsec` and `rationale`. The maximum cone including padding is 3,600 arcseconds.
- Measurement validation accepts a candidate ID or normalized observation. It validates URLs locally by default. Set `check_availability` to `true` to enable anonymous HEAD checks of eligible references. Supply TA records only when authorized to use them. The detailed report identifies policy defaults, validated, inferred, unresolved, inaccessible, skipped and inconsistent findings.
- Use a returned `alternatives` identifier to select a stellar or AGN assessment target. The assessment tools can reuse a vetting snapshot through its `snapshot_id`. In vetting, an optional `history_counterpart_id` requests separate historical point evidence at a selected alternative.

## Results and resources

Read `structuredContent.status` for `ok`, `empty`, `partial`, `unavailable`, `invalid_input` or `error`. Inspect individual provider outcomes for coverage, warnings and continuation. A partial result can still contain scientific evidence.

Read `ep://capabilities` for candidate source, local snapshot availability and optional live access status. Read detailed JSON at the returned `details.uri` in the same connection. `result.report_sha256` and `result.dossier_sha256` cover the exact report and dossier resource bytes, respectively. The result store keeps up to 16 results, at most 16 MiB total and 8 MiB per result. Its contents expire on eviction or connection shutdown. [Scientific workflow](scientific_workflow.md)
