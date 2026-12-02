# Provider capability matrix

Reviewed 2026-11-29. The EP row records a direct HTTP probe. Other rows inventory published interfaces and local code. See the M2.1 record below for subsequent SIMBAD verification.

| Provider | Documented capability or access result | Local reuse and remaining verification |
|---|---|---|
| [EP](../contracts/README.md) | OpenAPI 3.1.0 retrieved. Role-gated WXT/SY01 detection listing documented. | Verify public redistribution, individual detection retrieval and unresolved scientific fields. |
| [GCN](https://gcn.nasa.gov/docs) | Planned historical event context via EventArchiveProvider. Search archived notices and circulars, including follow-up reports. | See the [bounded record probes and per-type gaps](GCN_ARCHIVE_VERIFICATION.md). Trigger-window completeness remains unverified. Circular date filters use submission time. See the GCN decision in [the decision log](decisions.md). |
| [SIMBAD](https://docs.astropy.org/projects/astroquery/en/stable/simbad/simbad.html) | Synchronous TAP exact identifier and ICRS cone queries | Implemented in M2.1. See the query limits and field mappings below. |
| [NED](https://docs.astropy.org/projects/astroquery/en/stable/ipac/ned/ned.html) | Astroquery object and region lookup for extragalactic counterparts | Inspect masked redshifts, classifications, literature and coordinate conventions in authorized samples. |
| [ROSAT](https://heasarc.gsfc.nasa.gov/docs/archive/apis.html) | HEASARC archive discovery and VO queries | 2RXS, pointed PSPC, targeted Pleiades upper limits and ROSMASTER observation discovery. See the verified contracts below. |
| [eROSITA](https://erosita.mpe.mpg.de/erodat/apis/) | eRODat cone search in degrees (maximum 5°), release-specific native upper limits | DR1 and DR2 Main/Hard catalogues and release-specific positional limits. See the verified contracts below. |
| [Gaia](https://gea.esac.esa.int/archive/) | DR3 TAP identifier and cone queries | M2.3 implemented and tested offline. See the live verification limit below. |
| [ESA HILIGT](https://xmmuls.esac.esa.int/hiligt/) | Position-based multi-mission flux history with spectral and band options | Dedicated async provider replays the observed ESA client protocol. ROSAT survey and eROSITA results verified live. See the contract and overlap rules below. |

For every future adapter record endpoint, method, operation, access terms, release, input units, time systems, output columns, request limits, pagination, truncation, errors and a dated redacted sample. Existing archive CLI download, arbitrary TAP and product-access functions fall outside the proposed MCP surface. Local archive fixture checks exercise parsers with mocked transport.

## SIMBAD M2.1

Use `SimbadProvider().resolve_name(name)` for an exact SIMBAD identifier, or `cone_search(ra_deg, dec_deg, radius_deg)` for a cone in ICRS. The adapter issues an anonymous GET to the IDIA mirror at `https://simbad.idia.ac.za/simbad/sim-tap/sync` using TAP ADQL and JSON. It follows the identifier join and spherical predicate used in Astroquery. The returned ADQL records the precise search. [CDS mirror notice](https://simbad.cds.unistra.fr/) · [Astroquery SIMBAD documentation](https://astroquery.readthedocs.io/en/stable/simbad/simbad.html)

| Returned fields | Interpretation |
|---|---|
| `oid`, `main_id`, `matched_id` | SIMBAD internal object key, primary identifier, and exact matched alias for name searches. |
| `ra`, `dec`, `coo_bibcode` | ICRS position in degrees at catalogue epoch J2000 and its coordinate reference. Cone results include great-circle separation in arcseconds. Name searches have no positional center. |
| `otype`, `sp_type`, `morph_type` | Published SIMBAD object-type code, MK spectral type, and morphological classification, retained as returned. |
| `sp_bibcode`, `morph_bibcode` | References specific to spectral type and morphology. Missing values remain null. |

Each result extends the common ProviderOutcome with matches, endpoint, UTC retrieval time and a digest of the received body when available. The database release is unknown. Every matching row within the budget is independently eligible for inspection, including distinct objects at identical positions. The SIMBAD database citation is Wenger et al. (2000), 2000A&AS..143....9W. [CDS database and terms](https://simbad.cds.unistra.fr/simbad/) · [CDS type definitions](https://simbad.cds.unistra.fr/Pages/guide/otypes.htx)

The adapter accepts radii up to one degree and returns 50 rows by default (maximum 100). These are client budgets. It requests one extra row to detect truncation. A valid zero-row table gives `empty` with unknown coverage. Surplus rows, malformed responses or rejected rows give `partial` with failure kind `incomplete`. Valid rows in a partially valid table remain available. Never infer completeness or nearest-object rank from a capped set. Transport and TAP/HTTP failures give `unavailable` with distinct `network` and `service` failure kinds. The default socket timeout is 15 seconds. Transient network and selected HTTP failures receive at most one retry, after one second. Responses are capped at one million bytes. There is no automatic mirror switching or pagination.

The repository includes earlier verbatim [IDIA captures](../Simbad/README.md) and an [invented full-column response](../tests/fixtures/simbad_synthetic_cone.json) for deterministic mapping tests. The live check is opt-in with `EP_SIMBAD_LIVE=1 uv run pytest -q tests/integration/test_simbad_live.py`.

## NED M2.2

Use one shared `NedProvider` async context per running service. It implements `CatalogueProvider.cone_search(Cone)` and adds `resolve_name(name)`. Both return `ArchiveQueryResult[Counterpart]`. The adapter calls the current NASA/IPAC DBR GET services. Astroquery's current documentation uses a zero-radius target cone for its main source table. This adapter uses the documented object overview for richer classification evidence and the position cone for neighbours. [NED API specification](https://ned.ipac.caltech.edu/Docs::API/) · [Astroquery query implementation](https://docs.astropy.org/projects/astroquery/en/latest/_modules/astroquery/ipac/ned/core.html)

| Query | Input and mapping verified on 2026-12-01 UTC |
|---|---|
| OverviewOfObject | TARGET accepts names and aliases. The overview supplies a subset of cross-identifications. The adapter displays the first listed identifier and retains the full returned list. It reads heliocentric z and its uncertainty, physical type, morphology, activity, other classifications and the corresponding available field-specific bibcodes. |
| ConeSearchByPosition | LON and LAT are explicit degree strings in FK5 J2000, RADIUS is in arcminutes and MAXREC requests one extra row. Each row preserves the preferred name, physical type, nullable z, z flag and native separation. Canonical coordinates are ICRS degrees. The angular separation is computed in arcseconds from the query center. |

Local budgets are a one-degree maximum radius and 1–100 returned rows (default 50). Share the instance across callers so retries and concurrent requests use a single serial queue with at least one second after each response. Timeouts, retry counts and byte limits come from HttpPolicy. Multi-process deployments must coordinate their NED traffic. [Automated-query guidance](https://ned.ipac.caltech.edu/Documents/Guides/Interface/QueryAuto)

A validated OK response with zero available and returned rows yields empty with unknown coverage. An unresolved name produced a NED QUERY_STATUS error in the live probe. Transport and service failures return unavailable with a diagnostic. Malformed or inconsistent responses and truncated row sets return partial. Valid rows retain their order and no physical association is assigned. Returned data carry source URLs, retrieval UTC, request/response digests, row locators and original cells. The release was unspecified in the tested responses.

The offline fixtures are reduced VOTable extracts from the benchmark requests; explanatory descriptions and derived-diameter footnote text were omitted. The capture manifest records source payload digests and query information. The error capture used the invented identifier “EP MCP invented missing identifier”. The data are from the NASA/IPAC Extragalactic Database, funded by NASA and operated by Caltech. [Fixture manifest](../tests/fixtures/ned/captures.json) · [Acknowledging NED](https://ned.ipac.caltech.edu/Documents/Overview/Acknowledgments)

## Gaia M2.3

Use `GaiaProvider` as an async context manager. Both operations return `ArchiveQueryResult[Counterpart]`. A direct DR3 designation or numeric ID uses ESA TAP. Other names use an exact SIMBAD TAP identifier join to obtain DR3 cross-identifiers first. Multiple cross-identifiers are retained. An empty alias result means SIMBAD supplied no DR3 cross-identifier. Source identifiers are serialized as decimal strings to preserve all 64 bits.

Anonymous synchronous GET requests use ADQL, a maximum cone of one degree including padding, a default result limit of 50 (configurable to 100), and one extra row to detect truncation. Default transport limits are a 5-second connect timeout, 15-second read timeout, 45-second total budget per TAP call, two transient retries and 2 MB per response. The adapter records the ADQL, release, request URL, retrieval time and response digest. Overflow, malformed responses and rejected rows yield partial outcomes. Network, HTTP and TAP service failures have distinct details. Successful empty queries retain unknown coverage.

| Source | Fields and interpretation |
|---|---|
| `gaiadr3.gaia_source` | ICRS degrees at J2016.0 TCB, signed parallax and uncertainty in mas, two proper-motion components in mas/yr, G and BP−RP in magnitudes, dimensionless RUWE and available DSC Combmod star, galaxy and quasar probabilities. |
| `gaiadr3.vari_classifier_result` | Published variability type when available. The DSC probabilities are separate numeric fields in `original`. |
| `external.gaiaedr3_distance` | Published geometric posterior median and lower/upper quantiles in pc. EDR3 and DR3 share source identifiers and astrometry. The catalogue inference uses parallax uncertainty, zero-point treatment and a distance prior. A missing joined estimate stays null. |

For a catalogue-epoch search call `await gaia.cone_search(region)`. For a historical association pass the observation epoch as a TCB Julian year and an explicit discovery margin, e.g. `await gaia.cone_search(region, epoch_jyear=2024.5, motion_padding_arcsec=100)`. Choose the margin for the epoch baseline and motion range of interest. Candidates whose catalogue positions lie beyond that margin can be missed. Within the padded search, the adapter advances measured directions using constant transverse velocity, then computes great-circle separations and filters to the requested radius. The original coordinates remain in each row. Missing motion at a different epoch produces a partial result. Perspective acceleration and covariance propagation are outside this positional comparison.

[Gaia DR3 source data model](https://gea.esac.esa.int/archive/documentation/GDR3/Gaia_archive/chap_datamodel/sec_dm_main_source_catalogue/ssec_dm_gaia_source.html) · [Gaia DSC](https://gea.esac.esa.int/archive/documentation/GDR3/Data_analysis/chap_cu8par/sec_cu8par_apsis/ssec_cu8par_apsis_dsc.html) · [Bailer-Jones distance catalogue and ESA join guidance](https://bailer-jones.www3.mpia.de/gedr3_distances.html)

## ROSAT and eROSITA processed survey providers

Import `RosatProvider`, `ErositaProvider`, or `ErositaLimitProvider` from `ep_mcp.adapters.xray_surveys`. Use each as an async context manager and call `await provider.query_history(position)` to receive `ArchiveQueryResult[XRayMeasurement]`. The survey products represent integrated measurements. Passing a time window returns `unsupported` before contacting the service.

| Provider | Request and returned measurements |
|---|---|
| ROSAT | VizieR 2RXS. Each source may supply a 0.1–2.4 keV count rate and a separate absorption-corrected power-law fit flux. Their provenance shares the source ID and identifies each original field. |
| eROSITA catalogue | VizieR eRASS1 DR1 main catalogue. Each measured flux carries the 0.2–2.3 keV band and the published combined 1σ uncertainty when available. |
| eROSITA native limits | eRODat single-position GET for DR1 or DR2. Select a published band with the `band` constructor argument (default `024`). UL_B uses the smooth background. UL_S constrains a hypothetical additional source with the source-map background. Both retain exposure, confidence, spectral assumptions and the proximity flag. |

Catalogue providers accept `radius_arcsec` (default 90, maximum 3600) and `limit` (default 100, maximum 1000 source rows). The row budget applies before expansion into measurements. Results retain query parameters, response digest, retrieval time, release, source position and angular separation. Native catalogue flux units of mW m⁻² are numerically equivalent to erg cm⁻² s⁻¹. A successful empty cone leaves coverage unknown. The positional service distinguishes outside-release coordinates, zero exposure, usable limits, and incomplete or failed responses. A positional limit can coexist with a nearby catalogue detection.

[2RXS catalogue paper](https://doi.org/10.1051/0004-6361/201525648) · [eRODat API](https://erosita.mpe.mpg.de/erodat/apis/) · [DR1 upper-limit definitions and confidence](https://erosita.mpe.mpg.de/dr1/AllSkySurveyData_dr1/UpperLimitServer_dr1/)

### Pointed observations, explicit nondetections and release selection

All measurement providers implement `query_history(position)`. For a release-specific eRODat search, use `ErositaCatalogueProvider("DR2_Hard")` as an async context manager. Its `cone_search(region)` accepts the common `Cone` model and returns X-ray measurements. Observation discovery has a separate typed result, `ArchiveQueryResult[ObservationCoverage]`.

| Python provider | Verified schema and semantics |
|---|---|
| `xray_surveys.RosatProvider` | VizieR 2RXS. The provider requests ExiML (detection likelihood), ExpTime and Seq (survey field number) in addition to the source position, count rate, error and optional power-law fit flux. |
| `xray_surveys.RosatPointedProvider` | VizieR IX/30/2rxp. Crate and e_Crate are PSPC counts/s. ObsID identifies the observation. Seq, DetML, LhMdet, sequence/source flags and exposure are retained. LhMdet is a catalogue likelihood. The broad PSPC rate uses pulse-height channels 11–235. |
| `mission_tables.RosatPleiadesProvider` | HEASARC PLEIADXRAY. An explicit less-than qualifier on count_rate yields a PSPC upper limit for the named star. An all-limit result has status `nondetection`; a blank qualifier denotes a detection. Published S/N is retained when present. The count-rate band and limit confidence remain nullable. The paper's converted luminosity has a separate band definition. |
| `mission_tables.RosatCoverageProvider` | HEASARC SIA ROSMASTER. `query_coverage(region)` requests a discovery box of width twice the cone radius in degrees. Results retain the sequence ID, instrument, reported footprint, time metadata and exposure; repeated product rows for the same observation, instrument and footprint are collapsed. A box match leaves sensitivity and coverage at the target unknown. |
| `mission_tables.ErositaCatalogueProvider` | eRODat SCS VERB=3, with catalogue choices DR1_Main, DR1_Hard, DR2_Main and DR2_Hard. Main returns the detection-run 0.2–2.3 keV flux (band 1). Hard returns the selected 2.3–5.0 keV flux (band 3). Other native photometry, native units, DETUID, sky tile, exposure, catalogue likelihoods and errors remain in the original row. DETUID identifies a catalogue detection. |
| `xray_surveys.ErositaLimitProvider` | Pass `release="DR1_eRASS1"` or `"DR2_eRASSc3"`. DR1 accepts 021 (0.2–0.6), 022 (0.6–2.3), 023 (2.3–5), 024 (0.2–2.3) and 02e (0.2–5 keV). DR2 accepts 023 and 024. Both UL_B and UL_S retain the selected band and their background conventions. |

The provider reads native flux uncertainties only when the declared unit is flux-compatible. The DR2 Hard schema labels ML_FLUX_ERR_3 and ML_FLUX_LOWERR_3 as count/s, and ML_FLUX_UPERR_3 as energy flux. The result is partial with a warning. The lower uncertainty stays null; the upper uncertainty and original cells and units remain available. DR1 and DR2 remain separate releases. No inter-band or count-rate conversion is applied.

Fixture projections in `tests/fixtures/mission_tables/` retain observed FIELD names and units. The four Cen A SCS extracts contain one TABLEDATA row each. The VizieR samples near 3C 273 were bounded to one source and retain the provider overflow marker. The HEASARC Pleiades and ROSMASTER extracts project two rows into inline binary VOTables. Archive attribution belongs to VizieR/CDS and the catalogue authors, HEASARC, and the eROSITA-DE consortium. Tests generate empty, malformed and service-error variants locally.

[Pointed PSPC catalogue](https://heasarc.gsfc.nasa.gov/W3Browse/rosat/rospspc.html) · [Pleiades detections and upper limits](https://heasarc.gsfc.nasa.gov/W3Browse/all/pleiadxray.html) · [ROSMASTER](https://heasarc.gsfc.nasa.gov/W3Browse/rosat/rosmaster.html) · [eRODat service contracts](https://erosita.mpe.mpg.de/erodat/apis/) · [DR2 Hard field definitions](https://erosita.mpe.mpg.de/dr2/AllSkySurveyData_dr2/Catalogues_dr2/RamosM_DR2/eRASS3_Hard_v1.2.html) · [DR2 upper limits](https://erosita.mpe.mpg.de/dr2/AllSkySurveyData_dr2/UpperLimitServer_dr2/)

## ESA HiLIGT

`HiligtProvider` in `ep_mcp.adapters.hiligt` implements the common async X-ray history interface. Configure one mission per instance. The CLI and provider use the same mission list, request parameters and measurement-type rules.

```python
from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.services.history import group_history

position = EquatorialPosition(ra_deg=187.2779, dec_deg=2.0524, frame="ICRS")
async with HiligtProvider("RosatSurvey", sigma=3) as provider:
    history = await provider.query_history(position)
# Supply all native and HiLIGT results for this target in the same call.
groups = group_history([history])
```

### Transport contract checked 2026-12-01

ESA's implementation paper describes command-line URL queries. Inspection of the public web application showed that Submit dispatches one jQuery getJSON call per selected mission. The active JavaScript constructs an HTTPS GET to `https://xmmuls.esac.esa.int/ULSnewservice_passthru` with `mission, ra, dec, label, bands, FORMAT=JSON, ulsig, model, specparam, nh, usecat`. The observed single-target path returned a JSON array directly without a job token, credentials or a polling step. The version 1.7 changelog refers to the web client. Future backend compatibility is unverified. [ESA web application](https://xmmuls.esac.esa.int/upperlimitserver/) · [Submission code](https://xmmuls.esac.esa.int/upperlimitserver/index.js) · [Results view](https://xmmuls.esac.esa.int/upperlimitserver/output.js) · [ESA implementation paper](https://xmmuls.esac.esa.int/hiligt/hiligt_living_doco.pdf)

The adapter sends ICRS decimal degrees and the CLI defaults of 3 sigma, power-law slope 1.7, NH 3×10²⁰ cm⁻² and catalogue values enabled. Blackbody temperatures are converted from eV to keV for the request. Numeric fluxes, energies and errors come from each response. The common HTTP transport bounds retries, elapsed time and response size.

| Returned evidence | Common measurement |
|---|---|
| Populated count rate with its derived model flux | Separate count-rate and energy-flux detections. Both reference the same observation and band. Zero-valued upper-limit placeholders on eROSITA detections remain in the raw row. |
| Upper-limit rate or flux | Separate `upper_limit` quantities in ct/s and erg cm⁻² s⁻¹ where supplied. The reported `_ulsig` supplies the sigma convention. Fractional confidence stays nullable because the statistical procedure can depend on the mission. |
| Dates, model and observing context | Start and end epochs retain their lexical precision. The response row retains instrument, observation ID, exposure, filter, band, spectral shape, parameter and absorbing column. Time-window filtering is unsupported while the time scale of timezone-free strings is unverified. |
| Operation outcomes | A verified NoDataFound response yields empty with unknown coverage; an all-limit result yields nondetection. Inconsistent rows or incomplete metadata yield partial results. HTTP, network and mission failures remain distinct from empty responses. |

### Combining histories for one candidate

Use `group_history` before summarizing observations from more than one provider. Exact replayed measurements appear once. A count rate, its converted flux, alternative spectra and multiple energy bands remain individually inspectable. Group basis `observation_id` uses the mission and observation ID. Basis `overlapping_dataset` identifies evidence with an unresolved independent observation count.

For a single candidate the service groups ROSAT survey evidence with 2RXS and groups HiLIGT eRASS1 with native eROSITA survey products, including DR2 products that include the first scan. The eROSITA observation string in the verified response was a bracketed sky-tile number. It cannot establish a unique native source match. When both HiLIGT and native ROSAT pointed photometry are present, the service groups by instrument conservatively because the identifier namespaces can differ. The groups retain the underlying measurements, dates, IDs, flux units, releases and provenance.

The preserved Centaurus A response is in `tests/fixtures/hiligt/erass1-cen-a.json`. It is an actual response for eROSITA at (201.365°, −43.019°) with the defaults above, SHA-256 `ce22709a34cd0c6320bf06f4de6065f125f2046b12b244c2d2d2fd0487ea8c6b`. The existing ROSAT detection, limit and empty-response fixtures remain in `xray_archive/fixtures/`. The inspected submission script had SHA-256 `348b506a3ae2df0297d3c601f3ac0c5c090457631a1c2d9fcc77fd532831ca14`.

### Live candidate dossier and provider selection

Construct `AsyncSimbadProvider(mirror="harvard")` in an async context for the shared cone and name queries. Its validated TAP projection includes coordinate error axes and angle, with nullable confidence. The synchronous interface retains its existing projection. `GaiaProvider(archive="aip")` selects the alternate DR3 projection. A live Proxima lookup and a two-arcsecond cone both passed. The ESA fixture tests still cover the distance join. A fresh live ESA benchmark returned HTML on the identifier query.

`ClassicNoticeProvider` supports the Fermi, Swift and INTEGRAL burst indices. One call reads up to 65,536 index bytes and one bounded page of trigger files. Additional matching trigger files in the prefix get a continuation cursor. Reaching the byte ceiling leaves historical coverage incomplete even when that cursor is absent. `GcnViewerProvider` supplements these indices with broader historical Classic metadata and server-side pagination. Its date filter applies to index dates. The adapter pads dates by a day and checks the actual trigger timestamp. Delayed records outside the padding can be missed. Use `event_circulars` with the numeric Viewer event key for upstream report associations.

`WxtNoticeSnapshot` ingests supplied JSONL captures of the verified v7.3.0 EP/WXT alert schema. No authorized real capture was available for this exercise. Other modern topics and arbitrary schema versions remain unsupported. [Candidate dossier](SO_3181393_DOSSIER.md)

## M2.9 archive reliability audit

The normalized result reports the endpoint attempted, even if a network failure prevented retrieval. The returned count includes normalized records after validation, filtering, deduplication and any expansion into measurements. The query limit counts upstream objects, triggers or connection edges. Only NED and the GCN indexes with explicit totals supply a total count. A null total means the service supplied no validated total. A false truncation flag records the absence of a detected cut. Consult query completeness separately for failed requests, malformed rows and incomplete metadata.

Completeness applies to the requested operation and filters. For caller-driven GCN pagination, each result describes the requested page and whether further pages remain. Keep earlier pages and their diagnostics when following a cursor. For TAP cones, the provider consumes keyset pages internally within its overall row budget. It retains evidence from each successful page and returns partial results if continuation fails. Independent reads of a changing catalogue have no common snapshot guarantee.

| Interface | Request budget and continuation | Response and failure checks |
|---|---|---|
| SIMBAD | IDIA or Harvard sync TAP JSON. Multi-page async cones use ordered numeric OIDs, a strict lower bound and one lookahead row. Single-page cones sort the returned sample locally to avoid expensive server sorts. Default budget 50, maximum 100. The legacy synchronous client remains single-request. | Validate metadata, row projection, units and JSON structure. XML TAP errors carry service diagnostics. One retry in the async transport. |
| NED | IPAC DBR cone MAXREC with one lookahead. Default 50, local maximum 250. No verified continuation parameter. | Require OK status, native available/returned counts and VOTable schema. Preserve those counts across local clipping. Requests share a serialized queue. |
| Gaia DR3 | ESA or AIP sync TAP. Configurable cone page size and overall budget of up to 500. Ascending 64-bit source IDs with a strict lower bound. No offset or server cursor. | Check declared XML media type when supplied, reject HTML bodies, and require VOTable results, status, units and expected projection. Missing Content-Type still requires structural validation. Opt-in ESA fallback restarts on AIP only before collecting Gaia rows and records the ESA diagnostic. |
| ROSAT, eROSITA | VizieR and HEASARC TAP row budgets, eRODat cone service and local clipping, maximum 1000 source rows. ROSMASTER SIA is a bounded response. Positional eRODat limits are single-target requests. | VOTable schema, overflow and measurement units or native JSON structure, as applicable. No verified stable continuation across these projections. |
| ESA HiLIGT | One mission and position per JSON response. No advertised page, count or cursor. | Validate mission response, observations and quantities. A mission error and a validated NoDataFound response have distinct outcomes. |
| GCN | Circulars uses index pages of 1–20; Viewer uses GraphQL connections of 1–50; Classic uses 1–20 trigger files per page in a 65,536-byte index prefix. WXT uses a local capture bounded to 1 MiB and 1000 lines. | Circulars validates index totals and next links. Viewer validates pageInfo and reads totalCount when supplied. Classic binds the cursor to the index digest and reports an incomplete prefix. WXT validates each JSONL record. |

TAP MAXREC limits a response. ADQL TOP bounds the statement. Both sync and async execution support bounded queries. An async job changes the execution lifecycle and does not establish a continuation cursor. M2.9 uses synchronous requests, numeric order keys and page lookahead for the two verified catalogue projections. The other adapters retain their documented wire formats. Most validate parsed structure rather than HTTP media type. Shared HTTP defaults allow two retries for transport failures and HTTP 408, 429, 500, 502, 503 and 504, subject to Retry-After, timeout and byte budgets. [IVOA TAP 1.1](https://www.ivoa.net/documents/TAP/)

On 2026-12-02 a bounded one-row ESA sync request returned HTTP 200 and text/html. The page identified scheduled maintenance for Gaia DR4 preparations. Select AIP directly with `GaiaProvider(archive="aip")` or enable `fallback_to_aip=True` on the ESA provider. AIP omits the geometric-distance join and retains its own astrometric-error projection. [ESA Gaia TAP](https://gea.esac.esa.int/tap-server/tap/sync) · [AIP Gaia TAP](https://gaia.aip.de/tap/)
