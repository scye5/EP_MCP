# Development status — 2026-12-03

| Milestone | Status | Evidence or next gate |
|---|---|---|
| M0 foundation | Complete for the offline M0 scope. All 45 v1.2 export fields mapped. | Existing src layout and synthetic models retained. Lockfile, config and contract regression tests verified. |
| M1 EP data layer | Complete for offline inputs | SourceObservation, canonical projections, versioned metadata resolution and fixture/offline providers. |
| M1.1 real candidate validation | Complete for the 99-row local shortcut | [Validation report](M1.1_VALIDATION.md), XLSX and CSV loader, typed product references, nested parsing and workbook regression. |
| M2.0 shared archive infrastructure | Complete | Typed async provider interfaces, normalized evidence records, bounded HTTP, coordinates, cache and offline capability reporting. |
| M2.1 SIMBAD | Implemented and tested | Shared async TAP interface and original synchronous client. The live dossier uses the Harvard mirror. |
| M2.2 NED | Implemented and verified | Common async catalogue interface, NED overview and position cone. See the provider verification record below. |
| M2.3 Gaia | Live-tested through AIP | DR3 identifier, cone and astrometric uncertainty projection verified. ESA distance join remains offline-tested. |
| ROSAT and eROSITA survey providers | Implemented and live-tested | 2RXS, pointed PSPC, Pleiades limits, ROSMASTER image discovery, eROSITA DR1/DR2 Main and Hard catalogues and positional limits. See expanded verification below. |
| ESA HiLIGT history provider | Implemented; ROSAT survey and eROSITA live-tested | Shared CLI request contract, typed detections and limits, observation dates, spectral assumptions and grouped multi-provider evidence. |
| GCN and candidate dossier | Bounded live exercise complete | Classic notices and Circulars, historical Viewer event groups, WXT snapshot ingestion and an unresolved multi-match [candidate dossier](SO_3181393_DOSSIER.md). |
| M2.9 archive reliability | Implemented and tested | [Provider audit](provider-capabilities.md#m29-archive-reliability-audit) and [candidate counts](SO_3181393_DOSSIER.md). |
| M3.0 unified counterpart association | Implemented and offline-tested | [Search, identity, motion and positional ranking methodology](M3_ASSOCIATION.md). |
| M3 scientific assessment | Implemented and offline-tested | [Stellar, AGN and historical comparisons with ranked hypotheses and JSON dossiers](M3_ASSESSMENT.md). Real scientific acceptance awaits astronomer review. |
| M4 historical constraints | Implemented and independently live-tested | See the combined historical investigation verification below. |
| M5.1 runnable MCP server | Complete for fixture and offline EP use | [Stdio process, nine tools, detailed dossier resource and Inspector verification](#m51-runnable-stdio-server). |
| M5.2 live EP provider | Implemented against the pinned contract. Authenticated verification pending. | [Live snapshot, contract tests and public light-curve metadata probe](#m52-live-ep-api-provider). |
| M5.2.1 WXT SO discovery and science products | Implemented and mock-tested. Authenticated WXT replay pending. | [Mentor notebook, public GIF and FXT file probes, authorized acceptance gate](#m521-wxt-so-discovery-and-science-products). |
| M5.3 candidate investigation | Integrated and verified with fixtures and mocked live EP access. | [End-to-end stdio workflow and reproducible dossier](#m53-end-to-end-candidate-investigation). |
| M5 integrated release | Pending | Authorized EP access and astronomer-reviewed end-to-end benchmarks. |
| M6.0 scientific validation framework | Framework complete. Observed-data evaluation pending. | [Scientific audit, frozen synthetic controls and reproduction results](#m60-scientific-validation-framework). |
| M6.1 EP science product validation | Local metadata and public previews checked. Scientific product comparisons blocked on access. | [WXT replay, input hashes and outstanding product dependencies](#m61-ep-science-product-validation). |
| M6 preparation EP data semantics | Implemented and regression-tested. | [Mentor-confirmed WXT default and stable candidate lookup](#m6-preparation-confirmed-ep-data-semantics). |
| M6.2 counterpart validation | Development pilot complete. Scientific calibration and holdout review pending. | [Public references, bounded replay and astrometric checks](#m62-counterpart-association-validation). |
| M6.3 historical X-ray validation | Development pilot complete. Cross-mission calibration and review pending. | [Archive mapping, limit definitions and published variability](#m63-historical-x-ray-evidence-validation). |
| M6.4 stellar-flare and AGN validation | Development pilot complete. Scientific acceptance and WXT timing validation pending. | [Public-reference replay, luminosity checks and abstention metrics](#m64-stellar-flare-and-agn-hypothesis-validation). |

## Documentation review and decisions

The M1.1 shortcut satisfies the local real-candidate validation gate. M0 live probes remain pending. The current maintainer policy permits offline development. The engineering layout's server registration and transport dependencies belong to later implementation. Provider configuration describes intended modes. The reference archive and AGN packages are separate from the EP package.

The workflow's requirement for verified localization metadata coexists with provisional WXT calculations under the approved policy. Preserve assumptions and verification status through every calculation. The inventory documents external survey products and differing energy bands. Its catalogue nondetections and pointing metadata cannot establish an EP flux limit.

The original discovery note reports the serializer's available metadata. AGENTS.md subsequently supplies the confirmed flux unit, coordinate convention and UTC observation scale. A rounded arcsecond display is compatible with a native WXT arcminute default. See the [field contract](EP_DATA_CONTRACT.md), [verification checklist](API_VERIFICATION.md) and [decision log](decisions.md).

## Verification record

A clean environment was created from uv.lock with uv 0.13.10 and Python 3.12.16. The lock consistency check passed. The offline suite passed all 24 tests, including the quick-tool property inventory, YAML configuration, normalized synthetic records and existing mocked archive responses. Ruff passed across the repository and strict mypy passed on six EP package files. Python 3.11 compatibility has not been exercised here.

## Remaining verification

The supplied contract declares 17 quick-tool properties. The DSH v1.2 export inventory adds 28 fields beyond the named quick-tool properties. The exact field-set regression covers both groups. Physical flux interpretation, duration, identifier stability, historical metrics and processed light curves remain open. Live candidate access, redistribution, MCP Inspector and external integrations were outside this run.

## M1 offline acceptance

Construct MetadataResolver with the path to config/scientific_defaults.yaml. Pass it to FixtureEPProvider(resolver) or OfflineEPProvider(path, resolver). The offline JSON file contains a context object and a records array, as illustrated in [the synthetic export](../src/ep_mcp/adapters/data/synthetic_export.json). Both providers support list_candidates() and get_candidate(detection_id). A missing local ID yields None. Verified per-measurement attributes may be supplied directly to normalize().

Six invented detections exercise missing fields, artifacts, conflicting review labels, high flux, invalid coordinates and instrument conflicts. The supplied inventory extract contains field names only. Incorporating SO 3116547 awaits an authorized row and release terms. Verification used local contracts and synthetic inputs. The next integration milestone can consume these records offline while live EP acceptance remains deferred.

On Python 3.12.16, uv run pytest passed all 27 tests, uv run ruff check . passed, and uv run mypy passed for all ten EP package source files.

## M2.1 SIMBAD verification — 2026-11-30 UTC

Reviewed official CDS and Astroquery documentation and queried IDIA's TAP_SCHEMA.columns for all ten selected basic fields. The mirror confirmed degree units and separate coordinate, spectral-type and morphology references. A Harvard capabilities request timed out. The final opt-in integration test passed in 4.13 seconds on IDIA. It resolved HD 283750, recovered its object key within a five-arcsecond cone centered on its returned coordinates, and verified a successful empty lookup for an invented identifier. Live availability and database contents are mirror- and time-dependent.

The default suite passed 42 tests with the live test skipped. Ruff and strict mypy passed. Mocked tests cover mapping, input validation, error classes, bounded retries, malformed responses and truncation. The implementation and limits are recorded in the [provider documentation](provider-capabilities.md). Remaining catalogue adapters are separate milestones.

## M2.0 shared archive infrastructure

The [archive models](../src/ep_mcp/models/archive.py) provide typed catalogue, X-ray and event records with required source provenance. ArchiveQueryResult carries the original operation outcome, query, coverage, warnings and continuation information. A nondetection may carry a published upper limit. Native count rates retain their quantity and unit.

The [async provider interfaces](../src/ep_mcp/adapters/providers.py) expose catalogue cone, historical X-ray and time-window event queries. Use report_capabilities on configured adapters to inspect their declared operations and limits offline. These are internal contracts. Each adapter still needs verified upstream mappings.

Use one [ArchiveHTTP](../src/ep_mcp/adapters/http.py) async context per provider and event loop to share request spacing and Retry-After cooldowns. HttpPolicy sets timeout, attempt, backoff and response-size budgets. Errors include the failure category, attempt count, retryability and available HTTP status and delay. [Coordinate utilities](../src/ep_mcp/services/coordinates.py) require an explicit ICRS or FK5 J2000 frame and an angular unit for each cone. The caller must resolve the native frame from evidence before transformation.

The [cache interface](../src/ep_mcp/repositories/cache.py) supports configurable TTL and capacity. Its initial backend stores bytes in process memory. Use a separate cache instance per access scope, and include the full normalized scientific query, provider, operation and release in each key. Read and write failures can be reported as warnings while the provider continues.

Verification used installed conda packages with Python 3.12.16, Astropy 8.0.3 and HTTPX 0.28.1. The full offline suite passed 59 tests, including 13 shared-infrastructure cases. One opt-in SIMBAD live test was skipped. Repository Ruff and strict mypy checks passed. The existing synchronous SIMBAD adapter is still accessed through its original interface. Its migration to the async protocol is the next adapter integration task.

## SIMBAD query and fixture verification — 2026-12-01 UTC

The live IDIA test passed for exact-name resolution, a five-arcsecond cone and an empty lookup. The captured request/response pairs now run through the synchronous adapter offline. All 30 SIMBAD unit cases passed and exercised all 203 executable source lines measured by Python 3.12 stdlib trace (positive line numbers only). Branch coverage was not measured. The repository suite passed 75 tests with the opt-in live test skipped, and that test passed separately against IDIA. Ruff and strict mypy passed. Async CatalogueProvider conformance remains pending. [Captured queries and outcomes](../Simbad/README.md)

## M2.2 NED verification — 2026-12-01 UTC

Both local fixture replay and the live provider recovered NGC 4151 (G, Sy 1, z≈0.003326), 3C 273 (QSO, z≈0.158339), M 33 (G, z≈−0.000598, blank activity) and Abell 1656 (GClstr, z≈0.023997). The six-arcsecond cone near NGC 4151 returned multiple catalogue entries and exceeded the local five-row test limit. A 0.06-arcsecond cone at FK5 J2000 (13.12345°, −52.54321°) returned zero rows. Both cones retain unknown observational coverage.

The default suite passed 91 tests, with the two opt-in live tests skipped. The final six-query NED integration test passed separately in 19.01 seconds using EP_NED_LIVE=1. Ruff and strict mypy passed. Source contracts, fixture attribution and remaining release uncertainty are recorded in the [capability matrix](provider-capabilities.md). No release or counterpart identification was inferred. The next archive milestone can use the shared provider protocol.

## M2.3 Gaia verification

Ruff and strict mypy passed. The default suite passed 103 tests with three opt-in tests skipped. Synthetic TAP fixtures exercised a nearby star with precise positive parallax, a moving star entering a historical cone, high RUWE with negative parallax, missing parallax, and multiple matches. Name resolution, retries, bounded results, malformed responses and shared-interface behavior were tested with mocked transport.

The opt-in Proxima Centauri test (`EP_GAIA_LIVE=1`) was attempted with network access. The DR3 identifier query did not return parseable VOTable XML. A separate one-row ESA format probe returned HTTP 200 with content type text/html. The live cone assertion was never reached. Live verification of the ESA joins, returned column metadata and SIMBAD alias path remains pending. Only synthetic Gaia fixtures were stored. Work stopped at Gaia.

## ROSAT and eROSITA survey verification

Ruff and strict mypy passed. The default suite passed 120 tests with six opt-in live cases skipped. Catalogue tests replayed repository VOTables. Native-limit tests used synthetic JSON, including a flagged position, absent exposure and outside-release coordinates. Both standalone mission CLIs loaded with the system Python. A wheel build included the shared catalogue parser and the provider module.

All three opt-in live checks passed with `EP_XRAY_SURVEYS_LIVE=1`. VizieR returned a ROSAT 2RXS count rate near (187.2779°, +2.0524°) and an eRASS1 flux near (140.7857°, −61.7383°). eRODat returned DR1 band 024 positional limits at (194°, −5.7°). Live verification covered these three queries. Time-window filtering and DR2 mappings are outside the implemented provider capabilities. The next historical-constraints milestone is the common ESA HiLIGT adapter for observation-level detections and limits.

## Expanded ROSAT and eROSITA verification

Inspected VizieR field definitions before selecting source measurements, HEASARC TAP metadata and returned binary VOTables for targeted photometry and observation discovery, and actual eRODat SCS VOTables for all four release/catalogue combinations. Schema projections are stored as test fixtures. The earlier DR2 deferral is superseded.

Ruff and strict mypy passed. The default suite passed **135 tests** with **14 opt-in cases skipped**. Running `EP_XRAY_SURVEYS_LIVE=1 uv run pytest -q tests/integration/test_xray_surveys_live.py` separately passed **11 live cases**. These recovered ROSAT all-sky and pointed detections and PSPC/HRI observation metadata near 3C 273, a published PSPC upper limit for HCG 245, DR1/DR2 Main and Hard measurements near Centaurus A, a VizieR DR1 flux and both releases' native positional bounds. The DR2 Hard case verifies a partial scientific result with a usable flux and an incompatible native error unit.

Blank ROSMASTER footprint cells leave point coverage unknown. PLEIADXRAY limits apply only to targets in its published sample. Observation-level time-window filtering remains unsupported for these measurement providers. The DR2 Hard error-unit discrepancy needs archive or maintainer confirmation before changing its interpretation. [Contracts and limitations](provider-capabilities.md#pointed-observations-explicit-nondetections-and-release-selection)

## ESA HiLIGT verification

Verified the ESA browser's active GET construction and JSON dispatch against its public client code. The CLI and async adapter share request construction and measurement classification. Automated checks ran against the common provider interface and fixtures for detected, upper-limit, duplicate, malformed, empty and failed responses. Cross-provider tests cover RASS, eROSITA DR1 and ROSAT pointed data with unequal identifiers.

Ruff and strict mypy passed. The default suite passed **155 tests** with **17 opt-in cases skipped**. A separate `EP_HILIGT_LIVE=1 uv run pytest -q tests/integration/test_hiligt_live.py` run passed **all three live cases** in 13.43 seconds. ROSAT returned a detection near 3C 273 and an upper limit at (15.234°, +5.678°); eROSITA returned three eRASS1 detection bands near Centaurus A. Only these mission paths and the tested request settings were verified end to end.

Remaining limits are the unversioned browser transport, unverified uniform time scale for observation-window filtering and mission-dependent confidence conventions. The next historical-assessment milestone can consume grouped evidence while preserving each measurement's original band and model. [Contract and overlap handling](provider-capabilities.md#esa-hiligt)

## 2026-12-02 candidate dossier verification

The local SO 3181393 run returned five entries apiece from Harvard SIMBAD, NED and AIP Gaia DR3. Each query was truncated. The live GCN Viewer benchmark recovered historical notice bodies, a normalized localization and Circular 32681 through archive event 4124. The candidate search independently recovered a later GBM correction through the Circulars archive. Offline verification passed 173 tests with 21 opt-in cases skipped. Ruff and strict mypy passed. Separate live Proxima tests passed at AIP and failed at ESA, where the response was HTML. AIP distance posteriors and modern WXT HTTP history remain unverified. [Dossier and reproduction](SO_3181393_DOSSIER.md)

## M2.9 verification

The normalized archive result now carries returned and upstream counts, query limit, pagination support, cursor, truncation, completion and attempted endpoint. The dossier reports these alongside per-query diagnostics. SIMBAD and Gaia have bounded numeric-key cone traversal. NED verifies its available count against the returned rows. The candidate cone yielded 35 SIMBAD, 173 NED and 133 Gaia entries. The Harvard single-page request was verified separately after a sorted cone timed out. The Classic notice prefix remains incomplete.

Ruff and strict mypy passed. The default suite passed 181 tests with 22 opt-in cases skipped. The initial full live run passed 18 of 21. Retests passed for IDIA SIMBAD and the AIP identifier and cone. The added three-page AIP live test passed with seven distinct sources and a correctly flagged budget limit. The ESA benchmark failed at the identifier request. A separate one-row ESA probe confirmed HTTP 200 HTML announcing DR4 maintenance. ESA distance joins remain fixture-tested. No later milestone was started.

## M3.0 verification

The independent service queries SIMBAD, NED and Gaia through their existing bounded cone interfaces. Synthetic benchmarks cover singleton and competing candidates, star/AGN ambiguity, proper motion and correlated errors, missing uncertainties, empty and truncated results, and duplicate and conflicting catalogue identities. Analytic checks cover circular containment, a uniform background ratio and a propagated covariance with nonzero correlations. The full default suite passed 189 tests and skipped 22 opt-in live cases. Ruff and strict mypy passed. The optional extended Gaia AIP motion projection was exercised with a synthetic VOTable only. Work stopped at M3.0. [Scientific methodology](M3_ASSOCIATION.md)

## Historical X-ray investigation verification

The [investigation service](../src/ep_mcp/services/history.py) collects native measurement queries and separate coverage queries, groups overlapping survey products and optionally reports a flux in the requested band for each measurement. The [local candidate example](../examples/local_candidate_discovery.py) uses the resolved EP band. Empty catalogue cones retain unknown sensitivity. Native positional limits retain both background conventions and a nearby-source flag when reported. HiLIGT significance remains in the provider convention. The [scientific decision](decisions.md#historical-x-ray-investigation-v1) defines the conversion scope.

Both combined live benchmarks passed with `EP_HISTORY_LIVE=1` in 31.64 seconds. For 3C 273 the signed 2RXS fit exponent was −2.188. The 0.1–2.4 keV absorption-corrected flux of 9.839 × 10⁻¹¹ yielded a conditional 0.5–2 keV estimate of 3.708 × 10⁻¹¹ erg cm⁻² s⁻¹. ROSMASTER returned 61 metadata records with point coverage unknown. At SO 3181393 both native catalogue cones were empty, while HiLIGT returned a ROSAT detection and an eROSITA upper limit and eRODat supplied two positional bounds. None supported conversion to the inferred WXT band. Further EP enhancement assessment requires compatible absorption, bands and source attribution.

The full default suite passed 206 tests with 24 opt-in cases skipped. Ruff and strict mypy passed. [Offline benchmarks](../tests/science/test_historical_investigation.py) · [Combined live tests](../tests/integration/test_historical_investigation_live.py)

## M3 scientific assessment verification

Thirteen assessment cases exercised conditional stellar energetics, independent AGN host and event evidence, tied hypothesis ranks, flux-conversion and variability bounds, native archive provenance, and revision history. The offline CLI reproduced a synthetic saved dossier byte for byte. No upstream contracts changed in this milestone.

On Python 3.12.16, the locked test run passed 219 tests with 24 opt-in live cases skipped. A repository-only copy passed 215 tests with 28 skipped, including four tests that require the maintainer's local workbook. Ruff, strict mypy and the whitespace check passed. The bundled EP fixture is synthetic. The workbook remains local.

The scientific acceptance gate requires astronomer-reviewed real cases and authorized EP measurement metadata. No production population ranges were adopted. The next milestone is an integrated MCP dossier workflow and Inspector verification. [Assessment methodology](M3_ASSESSMENT.md)

## M5.1 runnable stdio server

Both `python -m ep_mcp` and the installed `ep-mcp` command launch the read-only server. The stdio transport exits cleanly on EOF and writes JSON lifecycle logs to stderr. Fixture mode uses the bundled EP export and synthetic archive records. Offline EP mode reads an authorized local JSON export and disables archive access by default. Existing public archive clients can be enabled explicitly with `--archive-mode live`.

The nine tools publish typed input and output schemas. The `SIM-001` fixture workflow returns a ranked catalogue alternative, Circulars context, historical measurements and pointing metadata, plus conditional stellar and AGN hypotheses. Individual deadline, provider failure, partial, empty and nondetection outcomes remain visible. The vetting reply includes a bounded summary and a resource URI for the full dossier. The external Python MCP test read and validated that JSON in the same stdio connection. [Tool usage](../README.md#mcp-tools)

| Verification | Result |
|---|---|
| `uv sync --locked` | Installed the console entrypoint. |
| `uv run pytest` | **249 passed, 24 opt-in live cases skipped** on Python 3.12.16 with MCP Python SDK 1.30.0. All 219 previous tests passed, including both in-memory MCP round trips. |
| `uv run ruff check .` and `uv run mypy --strict` | Both passed. Strict mypy checked 43 source files. |
| `uv build --wheel --offline --out-dir /tmp/ep-m51-dist` and `git diff --check` | Wheel build and whitespace check passed. |
| Inspector 2.17.0, Node.js 24.22.1, `--cli --method tools/list --strict` | Discovered all nine read-only tools with input and output schemas. No schema warnings were emitted. |
| Inspector `--cli --method tools/call` | All nine tools returned successful structured fixture results through the installed command, including listing, retrieval, catalogue search and vetting. Vetting returned `single_returned_candidate`, ten archive outcomes and a detailed JSON URI. |

The stdio verification ran outside the workspace sandbox after reproducing the same event-loop wakeup stall with a minimal MCP SDK server inside it. The protocol tests used synthetic data and required neither EP authentication nor archive network access. [Inspector commands](../README.md#mcp-inspector)

### Inspector acceptance test

On 2026-12-03, Inspector 2.17.0 used its `mcpdo` connection CLI to keep one fixture stdio session open across tool calls and the dossier resource read. Strict discovery was also run through the one-shot Inspector CLI.

| Check | Observed result |
|---|---|
| 1. Start | The installed `ep-mcp` process logged `server_started` with fixture EP and archive modes. |
| 2. Connect | Inspector initialized with server name `ep-mcp`, version `0.1.0`, and tools and resources capabilities. |
| 3. Discover | The tool list matched all nine expected names and included read-only annotations. |
| 4. Check schemas | All nine input and output schemas passed Draft 2020-12 checks. Key valid and invalid argument shapes were tested against discovery schemas. Strict Inspector discovery emitted no schema warnings. |
| 5. List | A two-row page returned `SIM-001` and `SIM-002`. Following cursor `2` returned a page starting at `SIM-003`. |
| 6. Retrieve | `SIM-001` validated as a normalized observation with a UTC timestamp, a 90-arcsecond radius, inferred containment metadata, and synthetic provenance. |
| 7. Search catalogues | The structured association validated against its result model. SIMBAD supplied one synthetic alternative, while NED and Gaia returned successful empty results. |
| 8. Vet and read the dossier | Inspector read the returned JSON resource in the same connection and validated it against the dossier model. It contained one catalogue alternative, one GCN Circular, three historical groups, four historical comparisons, three hypotheses, limitations, and provenance. |
| 9. Reject invalid inputs | Five calls returned `isError: true` with `status: invalid_input`. Warnings identified a missing candidate ID, a list limit above 50, a zero radius, conflicting target arguments, and an unexpected field. Submitted values and unexpected field names stayed out of the error details. |
| 10. Shut down | Inspector disconnected and reported an empty connection list. Stderr recorded one start and one stop for the connection, and the server exited with code 0. |

All nine tools were called successfully in the acceptance session. The invalid-input messages were made field-specific and covered by a regression test. [Persistent Inspector connection instructions](../README.md#read-the-dossier-in-inspector)

### Files and contract notes

- Entrypoints and configuration in `pyproject.toml`, `.env.example`, `src/ep_mcp/__main__.py`, `server.py` and `config.py`.
- MCP schemas and resource handling in `src/ep_mcp/tools/{schemas,operations,registration}.py` and `src/ep_mcp/repositories/results.py`.
- Provider composition and scientific reuse in `src/ep_mcp/adapters/{ep,fixtures,runtime,xray_surveys}.py` and `src/ep_mcp/services/{association,assessment,history,investigation,metadata}.py`. The packaged `src/ep_mcp/services/data/scientific_defaults.yaml` matches the repository policy.
- Regression coverage in `tests/integration/test_server_mcp.py` and `tests/unit/test_xray_surveys.py`. Usage and scientific decisions are recorded in `README.md`, this status file and `docs/decisions.md`.

M5.1 reuses the existing VizieR 2RXS mapping for an explicitly sized cone. No upstream contract or scientific formula changed. The MCP GCN path searches Circulars and reports its submission-time scope. Historical point limits are evaluated at the query centre. [Provider and scientific decisions](decisions.md#m51-mcp-provider-composition)

Live EP access and unresolved measurement semantics remain pending. Public archive construction and cleanup were exercised locally, and the live archive requests were outside this verification run. The next release gate is authorized EP verification and astronomer-reviewed real-candidate benchmarks. Work stopped at M5.1.

## M5.2 live EP API provider

Live EP mode is wired into both stdio entrypoints. It verifies a pre-issued TDIC token, then loads a bounded quick-tool candidate snapshot for the configured observation window. The existing candidate tools page local rows and retrieve details by SO identifier within that snapshot. The Python provider also supports WXT observation version navigation and paginated level-3 light-curve inventories. External archives default to offline in live EP mode. [Setup](../README.md#authorized-live-ep-mode)

The pinned contract and mock tests cover authorized requests, empty and malformed responses, missing fields, native provenance, ambiguous IDs, local candidate paging, archive cursor continuation, rate limits, token rejection and deadlines. The 2026-12-03 public probe returned one FXT level-3 FITS light-curve metadata record with selection version `01` and archive version `3bc`. It validated against the implemented page model. [Endpoints and probe](API_VERIFICATION.md#m52-live-provider)

- `src/ep_mcp/adapters/live_ep.py`, `models/ep_api.py` and the observation provenance model implement TDIC selection, normalization and metadata reads. The shared EP lookup and HTTP helpers support snapshot lookup, bounded token requests and cookie isolation.
- `src/ep_mcp/{server,config}.py`, `tools/{operations,schemas}.py`, `.env.example` and `config/providers.yaml` enable live mode with an explicit window and pre-issued token.
- `tests/unit/test_live_ep.py` exercises mocked TDIC through the provider and MCP. `tests/integration/test_live_ep_api.py` supplies opt-in authenticated checks. Existing bootstrap and stdio configuration tests cover the added mode.

The locked `uv run pytest` suite passed **283 tests** with **27 opt-in cases skipped**. This includes 33 synthetic TDIC cases and the existing fixture and offline tests. `uv run ruff check .`, `uv run mypy --strict` on 45 source files, and `git diff --check` passed.

All three opt-in authenticated checks were skipped because the environment did not provide an authorized TDIC token and candidate window. The outstanding release gates are an authenticated candidate and observation benchmark, a permitted WXT light-curve metadata example, and astronomer review of real dossiers. The numerical light-curve format and unresolved EP measurement semantics remain open.

## M5.2.1 WXT SO discovery and science products

The mentor notebook’s saved run contained 646 SOs. Its response confirms the notebook quick-tool array and gives concrete examples of the five link fields. The provider preserves the SO, Source and observation IDs and the original processing revisions. Authentication handling now distinguishes a legacy 200 error caused by an expired or rejected token from a rejected candidate request when `check_auth` still succeeds.

The anonymous preview probes recovered three distinct GIFs. The SO page redirected and review history returned 403. The separate public FXT inventory, detail and file operations returned a FITS light curve with a matching archive MD5. Astropy verified its HDUs. The notebook WXT observation’s anonymous image, light-curve and spectrum inventories returned 404. [Probe scopes and observed field mapping](API_VERIFICATION.md#m521-authenticated-wxt-so-discovery-and-science-products)

`src/ep_mcp/adapters/live_ep.py`, `models/ep_api.py` and `adapters/http.py` implement reference metadata, bounded GIF preview reads and the controlled WXT product metadata/content reads. The new results track SO and observation identity, product type, status, media type, format and provenance. The existing canonical observation schema serves both fixture and live rows. The Python adapter exposes content separately from the serializable record. [Provider usage](../README.md#authorized-live-ep-mode) · [Decision log](decisions.md#m521-wxt-so-product-evidence)

Mock coverage in `tests/unit/test_live_ep.py` includes open times, repeat Source IDs, versions, malformed and empty responses, missing links, route validation, credential rejection, file formats, size and checksum. `tests/integration/test_live_ep_api.py` adds opt-in GIF and controlled-file checks. The opt-in run reported five skips because the authorized token and window or the product selectors were absent.

`uv run pytest` passed **323 tests** with **30 skips** on the unrestricted rerun, including both real MCP stdio tests. Those two tests timed out under the workspace sandbox. `uv run ruff check .`, `uv run mypy` and `git diff --check` passed.

The next gate is a maintainer-authorized rerun of discovery and controlled retrieval on an approved WXT SO. WXT file availability, light-curve columns, time scale, calibration and the other unresolved scientific parameters remain pending. Work for this task stops at M5.2.1.

## M5.3 end-to-end candidate investigation

`CandidateInvestigationService` retrieves the canonical EP target from the configured provider or resolves a caller-supplied position. It coordinates the existing archive, positional association and assessment services. `vet_ep_candidate` retains the full dossier as an MCP resource. Its compact response includes a UTC start timestamp, monotonic elapsed time, scientific content digest, and per-provider outcomes.

The resource retains normalized EP fields and provenance, raw archive responses, ranked alternatives, historical measurements grouped by native evidence, uncertainty and band information, and conditional hypotheses. Exact repeat measurements collapse in the analysis while each distinct provenance record survives. Incomplete geometry leaves a candidate-bearing partial dossier with explicit skipped operations. Partial archive results and unusable catalogue astrometry retain the provider diagnostics and unrelated evidence. [Implementation decisions](decisions.md#m53-end-to-end-candidate-investigation)

The **synthetic** `SIM-001` example came from one `vet_ep_candidate` call and a resource read over real stdio. It contains one catalogue alternative, one GCN Circular, three historical groups, four historical comparisons, and three conditional hypotheses. Repeated calls produced byte-identical canonical dossier resources and digest `642801f525d718491d7fd131e30f17c1d70371f944df6a3cc9b5bdf5142c198a`. The example file is indented for reading. [Synthetic JSON dossier](examples/sim-001-dossier.json)

Fixture, offline, and mocked live EP acceptance use the same MCP schema. Tests exercise ambiguous and repeated catalogue rows, failed and timed-out archives, missing metadata, skipping unusable astrometry, and an explicit counterpart-position history query. The opt-in command `EP_TDIC_E2E_LIVE=1 uv run pytest -q -rs tests/integration/test_candidate_investigation_live.py` skipped because this environment lacked authorized TDIC credentials, a window, and an SO ID approved for public archive queries. The verification changed no upstream contract or scientific formula.

The complete `uv run pytest` suite passed **285 tests** with **28 opt-in cases skipped**. `uv run ruff check .`, `uv run mypy --strict` on 47 source files, and `git diff --check` passed. The full suite used the real MCP stdio subprocess outside the workspace sandbox, where SDK event-loop wakeups are available.

The main changes are in `src/ep_mcp/services/{candidate_investigation,investigation,repeated_measurements,association,history,assessment}.py`, `models/archive.py`, `adapters/runtime.py`, `server.py` and `tools/{operations,schemas,registration}.py`. Tests are in `tests/science/test_candidate_investigation.py`, `tests/integration/{test_server_mcp,test_candidate_investigation_live}.py`, and the mocked TDIC test in `tests/unit/test_live_ep.py`.

Scientific interpretation still depends on the localization confidence and energy band, the EP flux statistic and absorption convention, usable distances and reviewed population comparisons, and independent evidence of transient attribution. Circular search finds keyword or submission-time context. Historical limits constrain the query position and epoch, and ROSMASTER supplies pointing metadata. Authorized live end-to-end verification and astronomer-reviewed real-candidate benchmarks remain the next release gates.

## M6.0 scientific validation framework

The implementation audit covers EP metadata and localization, counterpart retrieval and ranking, Gaia epoch propagation and distances, historical X-ray detections and limits, and stellar-flare and AGN assessment. It also covers GCN context and dossier evidence scope. The framework records which quantities are confirmed, inferred, derived or unresolved and defines the independent evidence needed for each scientific claim. [Validation protocol](scientific_validation/VALIDATION_PROTOCOL.md) · [Uncertainty register](scientific_validation/SCIENTIFIC_UNCERTAINTIES.md)

The versioned benchmark manifest and reference-label schemas support synthetic controls and future independently reviewed observed cases. The frozen seed release contains 11 constructed cases and 27 labels. Empty and unavailable results, ambiguous associations, native upper limits, and AGN host versus transient evidence remain separately scoped. The three new contract tests check artifact integrity and hand-derived arithmetic. The full suite passed **288 tests** with **28 opt-in cases skipped**, and Ruff and strict mypy passed. Scientific metrics await an independently labelled cohort. [Dataset](scientific_validation/BENCHMARK_DATASET.md) · [Ground truth](scientific_validation/GROUND_TRUTH.md) · [Metrics](scientific_validation/METRIC_DEFINITIONS.md) · [Results and reproduction](scientific_validation/VALIDATION_RESULTS.md)

The M6 plan is to obtain authorized processed EP snapshots and authoritative field definitions, independently extract native catalogue and archive measurements, adjudicate the scoped case labels, then freeze the cohort and pre-register evaluation gates before scoring. Dependencies include an approved TDIC window and releasable case references, evidence for WXT localization and flux conventions and processed light curves, release-specific Gaia and X-ray reference records, and astronomer review of associations and transient attributions. Scientific algorithm changes and later M6 milestones were outside this work.

## M6.1 EP science product validation

The maintainer confirmed the 210 arcsec adopted WXT radius, arcminutes for reported native WXT `pos_err`, and stable candidate `id`. The quick-tool display representation retains its documented arcseconds. Measurement-specific shape and containment, WXT energy band, flux statistic, absorption convention and physical duration remain unresolved. [EP contract](EP_DATA_CONTRACT.md) · [Uncertainty register](scientific_validation/SCIENTIFIC_UNCERTAINTIES.md)

The measurement report and local replay independently checked the stored exports. All 99 joined rows agreed on identifier roles, processing fields, coordinates, observation time, exposure, and flux. Three anonymous quick-look files were reproduced by hash and inspected. The controlled WXT numerical products and associated records remain outstanding for the benchmark. The anonymous product inventories yielded 404 for all three types, review history gave 403 and SO detail redirected. The two exports contain only same-revision matches. [Measurement report and replay](scientific_validation/EP_MEASUREMENT_VALIDATION.md) · [Results](scientific_validation/VALIDATION_RESULTS.md#m61-ep-science-product-validation)

The workspace suite passed **323 tests** with **30 opt-in cases skipped**. Ruff and strict mypy passed. The M6.1 completion gate is an approved candidate row and processed image, numerical light curve, spectrum with background and responses, plus observation and revision metadata from the same observation and detector. [Verification scope](scientific_validation/VALIDATION_RESULTS.md#m61-ep-science-product-validation)

## M6 preparation confirmed EP data semantics

The WXT analysis radius is the mentor-confirmed default of **210 arcseconds (3.5 arcminutes)**. `DetectionLocalization.reported_radius_arcsec` retains the separately converted reported error. Native `pos_err` values and their arcminute unit, the quick-tool arcsecond representation, and the converted scale all have distinct provenance. Existing older observations can omit the new field. The confirmation supplies no containment value, and the existing 0.90 remains a provisional, separately sourced inference. [EP data contract](EP_DATA_CONTRACT.md) · [Uncertainty register](scientific_validation/SCIENTIFIC_UNCERTAINTIES.md)

EP `id` remains the canonical candidate-source lookup key in `Identity.id`. The original value and type stay in the native payload. A separately supplied `so_id` has its own optional field alongside `source_id` and `obs_id`. Mocked snapshot refreshes preserve candidate lookup when the processing version, SO ID and association ID change. Numeric native IDs, string export IDs and the quick-tool's documented SO key are covered by the relevant tests. Empirical product comparisons across real revisions still require an approved revision pair. The meaning of `source_id`, measurement-specific containment, the WXT energy band, flux statistic and absorption remain unresolved. [Synthetic dossier](examples/sim-001-dossier.json) · [Measurement validation](scientific_validation/EP_MEASUREMENT_VALIDATION.md)

A local normalization replay over **1,236** WXT export rows produced 1,236 unique canonical candidate IDs and a 210 arcsec default on every row. The separately converted reported errors ranged from **108.36 to 213.54 arcsec**. `uv run pytest -q` passed **333 tests** with **30 opt-in cases skipped**. `uv run ruff check .`, `uv run mypy --strict src/` on 45 source files, and `git diff --check` passed. The stdio subprocess tests used the unrestricted local runner for event-loop wakeups.

## M6.2 counterpart association validation

The pilot has six observed cases and five synthetic controls. Frozen catalogue results recovered the independently referenced identities in four of four resolved observed cases. Stellar ranks were 19 from WXT and 2 from FXT. The two catalogue-coordinate probes ranked the quasar and crowded galaxy host first. Every observed replay carries incomplete provider coverage. AIP received HTML and the ESA retry received HTTP 429. A separate published Gaia row confirmed position and covariance arithmetic in the stated linear model. [Scientific report](scientific_validation/M6.2_COUNTERPART_VALIDATION.md) · [Manifest](../benchmarks/counterparts/manifest.yaml) · [Machine-readable results](../benchmarks/counterparts/results.json)

The 3C 273 replay exposed a duplicate for the same quasar. The association matcher now recognizes exact numbered `3C` identifiers, with the named component retained separately. No numerical scientific acceptance criteria were set. The release gate remains an independently reviewed cohort with admissible negative cases, complete provider coverage, empirical motion and containment comparisons, and thresholds approved before holdout scoring.

`uv run pytest -q` passed **339 tests** with **30 opt-in cases skipped**. Ruff, strict mypy and `git diff --check` passed. The stored evaluation replays offline and includes counts and reasons for undefined metrics.

## M6.3 historical X-ray evidence validation

The pilot checked six public positions using the existing ROSAT, eROSITA and HiLIGT adapters. Separate native extracts verified sample identifiers, positions, exposures, uncertainties, fluxes and limits. The bounded catalogue cones, ROSMASTER pointings, explicit limits, and outside-release status remain distinct. A corrective live replay maps eRODat's `Position not in DE sky` response to `outside_release`. Exact retransmission left the ROSAT measurement count unchanged, overlapping survey products retained their evidence, and incompatible cross-mission comparisons yielded no flux ratios. [Validation report](scientific_validation/M6.3_HISTORICAL_XRAY_VALIDATION.md) · [Benchmark manifest](../benchmarks/historical_xray/manifest.yaml) · [Machine-readable results](../benchmarks/historical_xray/results.json)

The independent J0456−20 literature replay reproduced a consistent epoch ratio, a large rise and a lower bound in the published intrinsic rest-frame band under the explicit chronology assumption. Unverified time scale, count rates, incompatible bands and missing sensitivity withheld the corresponding comparisons. The scientific gate remains independently reviewed attributions, matched timing and sensitivity, compatible spectra and absorption, and statistical and systematic calibration. [Uncertainty register](scientific_validation/SCIENTIFIC_UNCERTAINTIES.md#historical-x-ray-evidence)

`uv run pytest -q` passed **345 tests** with **30 opt-in cases skipped**. Ruff, strict mypy and `git diff --check` passed. The benchmark evaluation reproduced the stored result offline with the frozen inputs.

## M6.4 stellar-flare and AGN hypothesis validation

The 12-case replay uses independent public follow-up and literature labels, frozen SIMBAD/NED name lookups, M6.2 cone snapshots and Gaia EDR3 geometric distances. It checks distance and flux uncertainty, stellar bolometric ratios, and conditional AGN luminosities separately from event classification. The selected sample has eight unresolved outcomes. The source evidence supports the published 2018 NGC 1566 enhancement. The baseline dossier reports the host and withholds a compatible flux ratio. [Validation report](scientific_validation/M6.4_PHYSICAL_HYPOTHESIS_VALIDATION.md) · [Manifest](../benchmarks/physical_hypotheses/manifest.yaml) · [Machine-readable results](../benchmarks/physical_hypotheses/results.json)

The benchmark exposed two catalogue interpretation defects. SIMBAD `LM*` now maps to the existing low-mass-star evidence path. LINER labels alone leave AGN evidence unresolved. No classification thresholds were introduced. Scientific acceptance still requires expert-reviewed holdouts, compatible measurement definitions, and temporal evidence. Numerical WXT light curves were unavailable and WXT flare duration and evolution remain unvalidated. [Decisions](decisions.md#m64-catalogue-classification-evidence)

`uv run pytest -q` passed **354 tests** with **30 opt-in cases skipped**. Ruff, strict mypy for the repository and benchmark scripts, and `git diff --check` passed. Offline replay reproduced the checked-in evaluation byte for byte.

## EP contract update

Candidate details and dossier resources return scoped image, light-curve, spectrum and TA JSON links. The EP reference layer retains original URLs, product revisions, observation and detector keys, native candidate/SO/source IDs, and field-level provenance. The quick-look byte retrieval path was removed. The controlled archive API remains a separate Python operation.

The independent TA probe returned one JSON row and confirmed the distinct review record, source and reviewer keys. The offline model preserves the native JSON, including additional fields and explicit nulls, with attributed supplementary review status. The probe establishes schema evidence for one example. Release and field coverage, personnel-data access policy, and catalogue independence remain open. [Verification](API_VERIFICATION.md#ta-json-schema-probe)

The mentor's 0.01–6 keV statement describes the general EP range. Measurements use verified dataset bounds when available and retain only the existing inferred WXT fallback when applicable. Flux statistic, absorption, WXT numerical timing and calibration remain unresolved. The next release gate is an authorized, independently reviewed cross-version candidate and measurement sample with dataset metadata. [Field contract](EP_DATA_CONTRACT.md) · [Uncertainty register](scientific_validation/SCIENTIFIC_UNCERTAINTIES.md#ep-metadata-and-identity)

`uv run pytest -q` passed **357 tests** with **31 skipped** using the existing environment outside the sandbox. Two MCP stdio tests timed out inside the sandbox on both the original revision and the updated code. `uv run ruff check .`, `uv run mypy --strict src/` and `git diff --check` passed.

## M6.1.0–M6.1.1 EP measurement contracts and metadata validation

The credential-free validator uses the packaged policy and accepts a local EP row or an existing normalized snapshot. It checks identifier mapping, angular ranges and declared coordinate epochs, reported positional-error conversions, flux values and units, dataset bands, exposure, UTC timestamps, and source provenance. Its versioned report preserves native representations and distinguishes missing, null, blank and invalid inputs. Existing provider and MCP schemas remain compatible. The report keeps unavailable measurements null and labels the WXT analysis inferences separately. [Field contract](EP_DATA_CONTRACT.md#m610m611-metadata-validation)

The validator replayed **1,236** processed WXT export rows and **99** shortcut workbook rows. Each snapshot passed with unique candidate keys and no invalid findings. All examined rows retained a null measured energy band and a separate WXT inference. These were local metadata checks. Empirical containment, flux calibration, source timing and dataset band verification still require matched measurement evidence. Work stops at M6.1.1. [Scientific uncertainty register](scientific_validation/SCIENTIFIC_UNCERTAINTIES.md#ep-metadata-and-identity)

The full `uv run pytest -q` suite passed **389 tests** with **31 skipped**. All **32** new metadata tests passed, covering the schema, value boundaries, null handling, provenance and compatibility. The suite used the existing environment outside the sandbox to exercise both MCP stdio tests. `uv run ruff check .`, `uv run mypy --strict` on 50 source files, and `git diff --check` passed.

## M6.1.2–M6.1.3 EP quick-look and cross-product validation

The local validator preserves original image, light-curve, spectrum and TA references and compares candidate, SO, observation, detector, source association, version and detection index where supported by the evidence. It distinguishes consistent, inconsistent and insufficient-information results. Optional anonymous HEAD checks report availability separately. The three notebook previews and the corresponding TA JSON URL returned HTTP 200 to independent HEAD probes. [Quick-look checks](scientific_validation/M6.1_QUICK_LOOK_VALIDATION.md)

The offline cross-product replay found consistent reference scope for **1,236** export rows and **99** workbook rows. The TA schema and identifier checks were exercised with synthetic captures. The existing example establishes the TA schema for one SO. TA release permissions, historical source linkage and equivalence of product contents across revisions still require attributed evidence. Work stops at M6.1.3. [Cross-product checks](scientific_validation/M6.1_CROSS_PRODUCT_VALIDATION.md)

The full `uv run pytest -q` suite passed **437 tests** with **31 skipped**. All **48** new validation tests passed, covering original URLs, missing and conflicting scope, TA schema and identity, and anonymous HEAD outcomes. The suite used the outside-sandbox runner for MCP stdio. Ruff, strict mypy on 53 source files, and `git diff --check` passed.

## M6.1.4 optional EP authentication isolation

The default fixture and offline paths remain credential-free. Explicit live mode uses a locally injected credential bound to a single stdio connection. Candidate tools and detailed resources verify live authorization before publication, and terminal expiry or revocation clears the protected snapshot and result store. Failed live access falls back to a supplied local export or an empty candidate source, with capability status discoverable at `ep://capabilities`. The existing MCP tool names and schemas are preserved. [Security](../SECURITY.md) · [Pinned behavior and verification scope](API_VERIFICATION.md#m614-optional-authentication-boundary)

Public metadata validation and anonymous quick-look checks remain independently available. The milestone covers the optional candidate metadata boundary. Work stops at M6.1.4 pending authorized confirmation of live TDIC lifecycle behavior and per-product release terms.

The full `uv run pytest -q` suite passed **451 tests** with **31 skipped**. It exercised real local MCP stdio with no credential and mocked TDIC access, expiry, revocation, identity isolation, transient failure and credential rejection. The suite used the outside-sandbox runner for stdio. `uv run ruff check .`, `uv run mypy --strict` on 54 source files, and `git diff --check` passed.

## M6.1.5 unified EP measurement validation report

Added `validate_ep_measurements` as a separate MCP tool. Its canonical JSON report combines field-level metadata findings, reference and cross-product checks, and optional TDIC capability status. The summary includes a digest of the report resource. Existing candidate dossiers and their MCP schemas are preserved. Reference conflicts, inaccessible resources, unresolved fields and skipped checks have explicit findings. [Report schema and usage](scientific_validation/M6.1_VALIDATION_REPORT.md)

The credential-free workflow generated a report through real MCP stdio. Mocked authenticated tests verified stable report bytes, protected resource access, and partial fallback after revocation. Numerical localization, light curves and spectral validation remain deferred to matched authorized products. Work stops at M6.1.5.

The full `uv run pytest -q` suite passed **456 tests** with **31 skipped**. The suite used the outside-sandbox runner for real stdio. `uv run ruff check .`, `uv run mypy --strict` on 56 source files, and `git diff --check` passed.
