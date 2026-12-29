# MCP tools and resources

Call `tools/list` for the session’s tools and inputs. Available actions depend on deployment, permissions and data sources. Anonymous sessions expose public queries only.

## Observations, reports and vetting

| Tool | Use |
| --- | --- |
| `check_ep_coverage` | Check WXT or FXT geometry by position and time. |
| `search_ep_fxt` | Use `observations` for coverage and `measurements` for authorized catalogue fluxes. |
| `get_ep_observation` | Navigate WXT versions by ObsID and detector or read authorized SO details. |
| `get_ep_products` | Use `inventory` for selections and `manifest` for references. Authorized actions include `metadata` and `processed` for level-3 light curves and spectra. |
| `search_ep_alerts` | Search a configured WXT Notice capture by trigger time, cone and SNR. |
| `get_ep_alerts`<br>`search_gcn_context` | Find GCN Circulars and ATels, or search GCN context by name or time window. |
| `search_archive_evidence` | Query `rosat_2rxs`, `allwise`, `alerts` or `hiligt` by position. Cached summaries are leads only. |
| `search_xray_counterparts`<br>`get_historical_xray_constraints` | Find X-ray matches and check point measurements and limits. |
| `validate_ep_measurements` | Check fields, units, identifiers and references. Optional `check_availability` sends anonymous HEAD requests. |
| `search_catalog_counterparts`<br>`vet_ep_candidate` | Find alternatives or build a dossier from a candidate ID, normalized observation or position. |
| `assess_stellar_flare`<br>`assess_agn` | Evaluate stellar flare or AGN hypotheses for a selected alternative. |

Grouped tools take `action` and `query`. Example input for `get_ep_products`

```json
{"action":"inventory","query":{"target_name":"EP241101a"}}
```

Supply either `target_name` or `obs_id`. Follow `next_offset` and copy a confirmed `manifest_queries` entry into `query` with `action="manifest"`. Preserve leading zeros in ObsIDs and versions. For ESA EPSA, set `backend="astroquery"` inside `query`.

For `search_ep_fxt` with `observations`, use `position` and `window` for point coverage. For an ESA cone, use `position` and `radius_arcsec` without `window`. For position-only vetting, include `radius_override_arcsec` and `rationale` in `search`.

## Snapshots, authorized data and sessions

| Tool | Use |
| --- | --- |
| `list_ep_candidates`<br>`get_ep_candidate` | Page the active snapshot or read one record by `candidate_id`. |
| `screen_ep_candidates` | Screen candidates for XRB-like and CV-like evidence using versioned rules. |
| `list_ep_transient_candidates`<br>`list_recent_wxt_detections` | Query by observation window or page WXT detections by ingestion time. |
| `resolve_ep_target`<br>`get_ep_first_observation` | Resolve a name or find the first recorded observation by `source_id`. |
| `search_wxt_observations`<br>`search_wxt_history` | Find WXT pointings or historical detections in a cone. |
| `list_pipeline_no_match_history` | Read pipeline no_match records by observation start over at most 24 hours. |
| `get_ep_ta_reviews` | Use `history` for one SO or `latest` for up to 100 SO IDs. |
| `get_ep_measurement_history` | Collect WXT history, TA, FXT and available level-3 samples by candidate. Check gaps and pagination. |
| `get_runtime_config`<br>`set_runtime_config`<br>`reset_runtime_config` | Inspect, change or reset session modes. Specify whether to clear cached results when prompted. |

## Reading results

Check `structuredContent.status`. `ok` means complete within scope, `empty` means no matches, and `partial` retains usable evidence. Check `warnings`, provider outcomes and pagination. `unavailable`, `invalid_input` and `error` indicate unavailable data, invalid arguments and execution failure respectively.

Read `details.uri` with `resources/read` in the same session. For large results, follow `details.transfer.first_uri` and each `next_uri` until null. Base64-decode each part, concatenate in order, decompress once with zlib and verify the transfer SHA-256 digests. Eviction or session closure invalidates the URI.

Anonymous clients can request output schemas with `"bao.ac.cn/ep-tool-output-schemas": true` or four tools per page with `"bao.ac.cn/ep-tool-pages": true` in `tools/list` `params._meta`. Pass `nextCursor` as `params.cursor`.
