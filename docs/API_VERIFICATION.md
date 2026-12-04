# EP interface verification

**Documented.** Both supplied JSON documents parse to the same OpenAPI 3.1.0 TDIC API 0.1.0 contract. Use the byte-preserved snapshot for schema locators and identity. The operation `notebook_wxt_so_by_time` documents GET on `/ep/data_center/api/wxt_source_candidates_by_time`. It selects latest available WXT/SY01 telemetry detections per observation and detector within an open observation-start interval of at most three days. Specify both timestamps and use degrees for a complete optional cone. There is no pagination. Boundary records need explicit handling when designing adjacent windows. [Pinned snapshot and digest](../contracts/README.md)

**Documented response and access.** Success is a quick-tool array, possibly empty. WXT_ACCESS or TA_TOOLS is required, with additional API eligibility for token use. A 200 error object or HTML permission response must be recognized before interpreting rows. Legacy candidate-list operations omit release filtering. XPhotonBank by-ID lookup uses another ID namespace and may create mappings. It cannot serve as the read-only WXT detail operation.

**Empirical observations.** The earlier discovery log records HTTP 200 for Swagger and its linked specification and 404 for the misspelled path. This M0 review compared local JSON and inspected the field definitions. No candidate request, token or real candidate response was used. [Discovery log](../contracts/README.md)

**Inferred definitions.** Apply only the WXT defaults and precedence documented in the [field contract](EP_DATA_CONTRACT.md). The OpenAPI describes the quick-tool display conversion explicitly. Access to documentation establishes neither data permissions nor verification of measurement-specific metadata.

**Unverified capabilities and checklist.** Obtain authorized redacted records and release terms. Verify detection lookup, ID persistence, actual auth/error variants, boundary and empty cases, request budgets, native null/sentinel encoding, and processed light-curve availability. Compare native and serialized fields and resolve flux statistic, absorption, historical metrics and localization confidence with the maintainer. Record test date, operation, permission scope, evidence digest and result for each authorized probe. External services retain their separate [capability matrix](provider-capabilities.md).

**Offline export evidence.** The DSH v1.2 report records 45 columns across its field tables and reports consistency across overlapping export windows. This is secondary evidence from the 2026-11-22 review. The pinned field-only extract includes the original report digest. Short-term overlap does not establish identifier stability across reprocessing. [Inventory extract](../contracts/ep-source-observation-inventory-v1.2.json)

## M5.2 live provider

The adapter uses the pinned TDIC API 0.1.0 contract. It sends the supplied `tdic-token` only to the fixed HTTPS TDIC host, with cookies disabled and redirects refused. The process keeps the existing token in memory and verifies it before requesting data. Token replacement requires a new provider context with the renewed secret. The documented `POST /ep/api/get_tokenp` issues a token and creates a login session. Issuance and renewal remain external to the read-only adapter. [Pinned interface](../contracts/ep-openapi.json)

| Method and path | Implemented use | Verification |
|---|---|---|
| `GET /ep/api/check_auth` | Require a positive authentication result and typed user identity. Retain the account ID only inside the provider to detect identity changes. | Pinned contract and synthetic responses, including 200 error objects, redirects, and 401/403. |
| `GET /ep/data_center/api/wxt_source_candidates_by_time` | One explicit, open UTC window of at most three days, with an optional complete cone in degrees. Load the unpaginated quick-tool array into a bounded snapshot. | Pinned contract and synthetic response tests. |
| `GET /ep/api/datacenter/obsevation_data/wxt_observation_detail/` | Version navigation by WXT observation ID and CMOS. Restrict lookups to keys present in the authorized snapshot. Retain URL references as metadata. | Documented response description and synthetic tests. The successful response has no formal schema in the pinned spec. |
| `GET /ep/api/science/observations/{instrument}/{obs_id}/products` | One page of level-3 `LC` products for WXT or FXT, or `BKLC` for WXT. Preserve archive version, manifest fields, access scope and continuation. | Pinned contract, synthetic pagination tests and the public probe below. |

The candidate list has no upstream pagination or documented read-only by-SO-ID detail endpoint. Candidate retrieval uses the stable decimal candidate key from EP `id` in the loaded snapshot. `NotebookQuickToolSO` documents `id` as its SO key. Preserve any separately supplied SO identifier in its own field. Duplicate IDs raise an ambiguity error. Adjacent query windows have open boundaries, so a detection exactly at a shared boundary requires an overlapping query. XPhotonBank uses a separate identifier namespace and its by-ID handler can write mappings.

The adapter retains native quick-tool fields, including absent versus null values, original flux strings and any `frac_flux`. It records a response digest, a request digest, a row locator, UTC retrieval time and the reported processing revision. The data release stays unreported. Invalid identity or localization can quarantine a row without erasing its native values. The quick-tool positional error is already in arcseconds. WXT containment and band defaults remain inferred only when the instrument is identified. Missing instrument, physical flux interpretation, ID persistence and numerical light-curve semantics remain unresolved.

**Observed public product metadata on 2026-12-03.** An anonymous GET using the example observation `06800001353`, detector `FXTA`, selection version `01`, level 3 and product type `LC` returned HTTP 200 JSON with SHA-256 `c04e175aef77327d46606725a94a6d16b5bd45d5e8dec979896e28297bb9b7b5`. The response validated as one public, complete metadata page with no continuation. The product advertised `application/fits` and reported archive version `3bc` independently of selection version `01`. The probe used metadata only. It establishes availability of this FXT inventory entry. WXT candidate-linked light curves, numerical columns, time scale and calibration still need an authorized benchmark. [Public LC inventory](https://ep.bao.ac.cn/ep/api/science/observations/FXT/06800001353/products?level=3&detnam=FXTA&version=01&product_type=LC&page_size=1)

**Authenticated verification pending.** Running `EP_TDIC_LIVE=1 uv run pytest -q -rs tests/integration/test_live_ep_api.py` produced three skips because this environment lacks an authorized token and observation window. The public inventory probe provides separate evidence. Authenticated listing, ID lookup, observation version navigation and private product access still require maintainer-authorized verification.

## M5.2.1 authenticated WXT SO discovery and science products

The mentor notebook’s saved run returned 646 SO rows for `2026-11-01T00:00:00 < obs_start < 2026-11-02T00:00:00`. Its notes reflect a backend review on 2026-11-08. The adapter sends whole-second UTC converted to the server’s offset-free representation and passes `ra`, `dec` and `radius` together in degrees when requested. TDIC handles available-telemetry and latest-version selection per observation and CMOS. The adapter retains each returned SO ID, Source ID and version and flags any returned timestamp outside the open interval as quarantined. Empty arrays are successful. The notebook and pinned contract document the need for `WXT_ACCESS` or `TA_TOOLS` and API eligibility. If the candidate endpoint returns a legacy HTTP 200 error object, the adapter rechecks `check_auth` to distinguish rejected credentials from a candidate-request error. [Pinned interface](../contracts/ep-openapi.json)

The notebook displayed five **string** references from one SO. They are preserved in the native payload and canonical `products` section. The reference operation reports absent, null or blank links as missing and the native payload preserves the original distinction.

| Field | Meaning in the observed payload | Anonymous HTTPS probe |
|---|---|---|
| `url` | SO detail page keyed by SO ID | HEAD returned 302. The redirect target was left unchecked. |
| `image_url` | Observation and CMOS image preview keyed by processing version | GET returned a 30,076-byte GIF, 850 × 680 pixels. |
| `light_curve_url` | Light-curve preview keyed by observation, CMOS, detection-index path segment and version | GET returned a 26,208-byte GIF, 850 × 680 pixels. Its relationship to `lc_url` remains unresolved. |
| `spectrum_url` | Spectrum preview with the same path keys as the light-curve preview | GET returned a 9,985-byte GIF, 850 × 680 pixels. |
| `records` | SO review-history page keyed by SO ID | HEAD returned 403 JSON. The value is a link to review history. |

The earlier GIF checks used bounded anonymous GETs to the exact notebook routes without cookies, credentials or redirects. The SHA-256 digests in the table’s preview order are `7d73b5a3caff705e14e33e5e7132e56517f4cabd0667ad45bf583f504469bb6a`, `160b92e539229a1cda350b00547ecf4158f8762504e7a392beeebb6f003da101` and `cb2395b90b786163577c9ccd6ecd99a33a1533ee7e4a38dd941e58acf645ac33`. Access was verified for that example only. The current adapter reads the relevant IDs and revision from the recognized URL pattern and returns reference metadata with unverified access. Candidate lookup and dossier tools use the same snapshot for quick-look and TA JSON links.

The controlled science API is a separate Python-provider interface. Its content operation has no MCP registration and is independent of the SO product links.

| Controlled science API | Implemented operation |
|---|---|
| `GET /ep/api/science/observations/{instrument}/{obs_id}/products` | List a level-3 image, light-curve or spectrum inventory page. Preserve archive access scope, revision and cursor. |
| `GET /ep/api/science/products/{product_id}` | Read file metadata under the authenticated identity. Use the opaque inventory-issued ID and verify observation, CMOS, selection version and controlled content path. |
| `GET /ep/api/science/products/{product_id}/content` | Recheck detail and fetch one bounded file. Inspect FITS or PNG signature and content type. Check size and case-insensitive MD5 when supplied. Record failure status without returning file data for denied, interrupted or invalid responses. |

The WXT controlled file association is scoped to the observation, CMOS and exact selection revision. Product metadata has no SO index. A WXT inventory can therefore contain multiple detector products, and the caller selects the intended inventory item. Archive revision and candidate revision are retained independently. A controlled 404 can mean missing or inaccessible. Metadata rejection raises a typed provider error. Failures after metadata resolution return an unavailable content result with the archive metadata and diagnostic status. Both retrieval paths use HTTPS verification and refuse redirects. Only the documented API reads receive the TDIC token. [Pinned interface](../contracts/ep-openapi.json)

An anonymous follow-up on the documented **FXT** example returned HTTP 200 for detail and a 57,600-byte `application/fits` file. The archive MD5 matched case-insensitively, the file’s SHA-256 was `5171d43a4a2e9af83f332b5de9b8fb2940bcd776f279282136745270aae28f8c`, and Astropy verified the PRIMARY, RATE and GTI HDUs. Anonymous `IMG`, `LC` and `PHA` inventories for the notebook’s WXT observation, CMOS and selection version each returned HTTP 404. An authorized WXT benchmark is still needed for controlled file availability, numerical columns, timing and calibration. Flux statistic and absorption, containment, event duration, physical Source ID semantics and empirical comparisons across revisions remain open. [Public FXT inventory](https://ep.bao.ac.cn/ep/api/science/observations/FXT/06800001353/products?level=3&detnam=FXTA&version=01&product_type=LC&page_size=1)

## TA JSON schema probe

On 2026-12-04, an independent, bounded HTTPS GET to the documented `/ep/api/datacenter/so/{id}/ta_records` route for the mentor notebook SO returned HTTP 200 `application/json` and a one-row array. The request used no credentials or redirects, and the inspection retained only schema information and the response SHA-256 `58e70a2539e266b87b852d40f124e1e35d1afc35170279ec495273e06275ce73`. The operation has a prose description and no formal success schema in the pinned OpenAPI. The path key is the SO ID. [Pinned operation](../contracts/ep-openapi.json)

| Native JSON fields | Observed type in the sample |
|---|---|
| `id`, `src_id`, `ta_id` | Integer review record, source and reviewer IDs, respectively. |
| `src_type`, `category`, `classification`, `simbad_name` | String. |
| `ref_flux` | JSON number. Its unit, band and definition were unverified. |
| `update_date` | String. The contract attributes it to the row's creation time and gives no timezone. |
| `comments`, `tags` | Null. Their non-null variants were untested in this probe. |
| `ta` | Object. Its `id` was an integer and `name` and `email` were strings. |

The response includes personnel metadata. The MCP link carries no TA response fields and does not establish release permission. The single response establishes the observed field names and types for one SO. Field optionality, access across accounts and releases, and independence from catalogues remain unresolved. The offline tests use synthetic records to exercise nulls, additional fields and ID separation.

## Flux metadata verification

The mentor confirms the general EP flux range of 0.01–6 keV and dataset-specific measurement bands. No live band fields were verified in the candidate serializer. Attributed metadata supplies the actual bounds when available, with the existing WXT band used only as an inference. Flux statistic and absorption remain unresolved where unspecified. [Band resolution and input format](EP_DATA_CONTRACT.md#dataset-dependent-flux-bands)

## M6.1.4 optional authentication boundary

The pinned `GET /ep/api/check_auth` operation returns `authenticated` and a current user object with an integer ID and permission names. The WXT candidate list requires `WXT_ACCESS` or `TA_TOOLS` and token API eligibility. The server checks those permissions and the same account before releasing live candidate metadata or its cached result resources. It recognizes HTTP 401/403, login redirects and the documented HTTP 200 error envelope. TDIC can use the same envelope for invalid or expired credentials and missing API eligibility. [Pinned operations](../contracts/ep-openapi.json)

The documented `POST /ep/api/get_tokenp` describes a seven-day lifetime from issuance. The pinned interfaces give no verified expiry timestamp or client revocation operation. The server can enforce a known expiry supplied at local injection. It treats upstream denial after authorization, loss of WXT permissions, or a changed account as withdrawal of local access. Token issuance and renewal stay external to MCP.

One opted-in stdio connection owns the live provider and its protected result store. MCP exposes availability through `ep://capabilities` and preserves the existing tool schemas. A failed live provider leaves the configured offline snapshot or an empty local source, public metadata checks, and anonymous quick-look validation available. Verification used mock TDIC responses and real local MCP stdio. Live expiry, renewal and revocation behavior await authorized deployment evidence. [Security policy](../SECURITY.md)
