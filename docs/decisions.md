# M0 decision log

2026-11-29 — Schema 0.1 represents internal processed metadata. Synthetic IDs and examples establish validation behavior only. Original localization and flux fields retain provider units and conventions. A radius is optional. Preserve ellipses or maps in the original representation pending verified mappings. Confidence is an optional probability fraction. Preserve native sigma conventions separately until a justified conversion exists.

Preserve lexical observation epochs and their stated scales. Normalize evidence retrieval timestamps to UTC. Signed finite flux estimates, measured zero, a reported bound and absent measurements carry distinct meanings. Coverage and operation status are independent. A pointing or empty catalogue query alone leaves sensitivity unknown.

Scientific calculations and classifications await later milestones. The scientific workflow requires comparable bands and absorption conventions, evidence for association, separate host and transient assessments, and human review of population thresholds. The maintainer must approve EP semantics before M1.

2026-11-30 — Adopt the maintainer's confirmed J2000, degree, UTC, flux-unit and percentile conventions. Apply inferred metadata per attribute and instrument. Quick-tool position errors already use arcseconds. The native 45-field inventory remains a separate evidence requirement. Fixture and offline development may proceed before authorized candidate access.

2026-11-30 — Located the DSH v1.2 report and pinned its section 4 field names and document digest. Use this inventory for export coverage and TDIC 0.1.0 for serializer semantics. Preserve ambiguous position-error units for review. The v1.2 report's proposed interpretations of frac_flux are superseded by maintainer policy.

## M1 offline observation normalization

A snapshot carries its origin, release, retrieval time, synthetic flag and serializer. Detection lookup is scoped to that snapshot and rejects duplicate detection IDs. The native payload and field locators share the snapshot provenance. A conflict between an explicit measurement unit and the quick-tool serializer leaves the radius unresolved and retains both the measurement evidence and serializer identity. An instrument conflict suppresses instrument-specific defaults. The field-only inventory provides no authorized row fixture for SO 3116547.

2026-11-30 — Mark rows with invalid RA, Dec or historical percentile as quarantined in serialized provenance and retain their original payload for inspection. Missing values alone do not trigger quarantine. Record per-attribute conflicts when verified measurement metadata overrides an applicable inferred WXT convention. The documented quick-tool serializer conflict rule still applies.

## M2.1 SIMBAD

Use the CDS-listed IDIA mirror for bounded read-only TAP queries. Keep SIMBAD object types and their associated measurement references on catalogue rows. For cone queries, record separation from the supplied ICRS center and preserve distinct object IDs even at identical positions. A catalogue association or source classification requires separate assessment.

## M1.1 local shortcut — 2026-12-01

Use SO id for snapshot-level duplicate checks and preserve each occurrence and revision. Keep the two light-curve columns as distinct product roles. Treat no_match as an upstream classification label. The workbook supplies direct evidence for these mappings and retains all inferred WXT metadata under the existing policy. [Validation report](M1.1_VALIDATION.md)

## M2.0 shared archive outcomes

Reuse the existing Provenance and ProviderOutcome records. Preserve a reported X-ray quantity, unit and measurement kind independently. Permit an archive nondetection to carry a published upper limit and leave unknown coverage explicit. Require an explicit frame for coordinate transformations. The process-local TTL cache is replaceable through ArchiveCache.

## M2.2 NED catalogue semantics

Use NED's overview for name resolution and its published activity and morphology references. Keep physical type, activity class and signed heliocentric redshift independent. Use FK5 J2000 at the service boundary and ICRS in the shared localization. A blank activity field is missing evidence. A cone row is a candidate association. NED's successful empty cone and its explicit name-resolution error have separate outcomes. [Verified contract](provider-capabilities.md)

## M2.3 Gaia astrometry and association

Preserve signed parallaxes, nullable uncertainties, RUWE and published classifications. Use the Bailer-Jones geometric distance posterior when available. Leave suitability for a stellar-flare interpretation to the scientific assessment. For epoch-dependent separations, record the target epoch and caller-selected search padding, preserve native astrometry and require both proper-motion components. An absent cross-identifier or an empty cone supplies no physical identification. [Gaia query and measurement contract](provider-capabilities.md#gaia-m23)

## ROSAT and eROSITA survey measurements

Keep a ROSAT source's count rate and optional published fit flux as separate measurements. Preserve the release and fitted-model context. A catalogue cone can include unrelated detections and has unknown sensitivity at its centre. For native eROSITA positional bounds, preserve both background treatments and the nearby-source flag. Report successful bounds as upper-limit measurements with covered status and leave the detection assessment to the vetting workflow. [Survey provider contract](provider-capabilities.md#rosat-and-erosita-processed-survey-providers)

## ROSAT targeted limits and eROSITA release-specific errors

Use a published rate-limit qualifier for ROSAT nondetections. Catalogue absence and ROSMASTER observation discovery each retain their own outcome. Use the selection-band flux of each eRODat catalogue as the detection measurement. Keep native multi-band rows, identifiers and likelihoods with that measurement. For DR2 Hard, retain the inconsistent published flux-error units and return partial evidence until the archive or maintainer confirms the mapping. [Inspected schemas and release-specific fields](provider-capabilities.md#pointed-observations-explicit-nondetections-and-release-selection)

## HiLIGT measurement type and shared observations

Use the observed ESA client protocol with bounded single-mission requests. Preserve the returned spectral model, dates, count rates, fluxes and limit significance. A zero placeholder accompanying a measured rate contributes no upper limit. A flux conversion and its underlying rate share observing data. When native and HiLIGT products can reuse a survey scan or pointed observation, retain their measurements in an overlap group and leave the number of independent observations unresolved. [Provider contract](provider-capabilities.md#esa-hiligt)

## 2026-12-02 — GCN historical event context

Use the existing EventArchiveProvider interface for the first GCN adapter. Search both archived notices and circulars. Preserve each report’s original URL, event identifier, reported trigger time, coordinates and positional uncertainty, reporting instrument, event classification, fluence, spectral parameters and follow-up observations when supplied. Keep units, confidence levels and spectral model with the reported values. Missing fields remain nullable. Keep later follow-up and revised localizations attributable to their individual reports.

Prefer New GCN historical sources. The Circulars archive groups reports by event and filters dates by submission time. Retrieve associated follow-up circulars even when published after the trigger search window. GCN Viewer links events to Classic-format notices. Verify historical access for each notice type and record partial coverage when a relevant archive is unavailable. Kafka JSON streaming belongs to a future background service. [Circulars archive](https://gcn.nasa.gov/docs/circulars/archive) · [Notices archive](https://gcn.nasa.gov/docs/notices/archive) · [Notice distribution](https://gcn.nasa.gov/docs/notices)

### Circular submission windows and continuation

The GCN Circulars adapter interprets a supplied window as an inclusive UTC submission interval. It checks the JSON creation timestamp after calendar-date discovery. The physical event epoch stays nullable. A keyword search without a window permits later follow-up submissions. One call reads one bounded index page and its individual records. Continue with the same filters and page size whenever the provider returns a cursor, including when local time filtering removes every row on a page. Coverage remains unknown. [Local candidate exercise and contract](GCN_ARCHIVE_VERIFICATION.md)

For the SO 3181393 positional benchmark, compare spherical center separations and test intersection when both inputs specify circular regions. Keep unqualified statistical angular errors as reported. Leave probability-map overlap unresolved until the published map is evaluated. [Report-specific uncertainty conventions and results](GCN_ARCHIVE_VERIFICATION.md#positional-comparison-for-so-3181393)

### Trigger-time discovery, report identity and catalogue uncertainties

The Fermi, Swift and INTEGRAL Classic burst indices supply the trigger time for each linked notice file. Keep each notice block and its revision-specific localization. The Viewer uses a separate index date and can assign the same event key to notices and Circulars. Filter the returned trigger timestamps in UTC and retain the query's date padding, pagination and coverage limits. A matching mission trigger number links reports. An exact archive event identifier supplies a separate basis for grouping follow-ups. Neither operation identifies the EP candidate. The WXT v7.3.0 snapshot reader uses the publisher's ICRS, error-region and containment conventions, including the distinction between a scalar radius and an ellipse. [Classic archive](https://gcn.gsfc.nasa.gov/archives.html) · [HEASARC Viewer](https://heasarc.gsfc.nasa.gov/wsgi-scripts/tach/gcn_v2/tach.wsgi/) · [WXT schema](https://gcn.nasa.gov/schema/v7.3.0/gcn/notices/core/Localization.schema.json)

SIMBAD's asynchronous projection keeps the reported coordinate error axes in mas and angle in degrees. Their containment is unresolved. The AIP Gaia DR3 projection preserves reference-epoch coordinate errors, correlation and native motion units. ESA remains independently selectable with its geometric-distance join. AIP's schema probe exposed no matching posterior columns. Keep both Gaia projections attributable to their archive. [AIP Gaia TAP](https://gaia.aip.de/tap/) · [SIMBAD TAP](https://simbad.cfa.harvard.edu/simbad/sim-tap)

### M2.9 archive result counts

Count normalized records after mapping and retain upstream totals in their native query scope. This matters for trigger-time filtering and for products where one source yields several measurements. An exhausted query carries no implication about physical coverage or association. For SIMBAD and Gaia, order cone pages by numeric catalogue identity and retain each page's evidence. Report the primary endpoint diagnostic if the caller enables Gaia fallback. [Provider audit and limits](provider-capabilities.md#m29-archive-reliability-audit)

### M3.0 positional association

Adopt the versioned independent positional service. Preserve unresolved catalogue errors explicitly and label EP-only conditional scores. Require an attributed background density to emit a positional likelihood ratio. Cross-catalogue merges require shared catalogue designations. Preserve conflicting identities, truncated searches and alternative classifications. [Methodology and applicability](M3_ASSOCIATION.md)

### Historical X-ray investigation v1

Keep center-position photometry, catalogue cone searches and region-level coverage metadata as separately scoped operations. The group key describes shared data and does not establish a common source identity. Keep the native measurement and provenance with every band estimate, including the upper-limit convention, probability when supplied and background statistic.

For absorption-corrected power-law energy flux with a measurement-specific index Γ, scale by the ratio of the target and native integrals of E^(1−Γ). Use the logarithmic integral at Γ=2. Restrict conversion to sub-bands of the published band. Scale reported flux errors and limits at fixed shape. Fit-index uncertainty and its covariance with normalization are outside the quoted uncertainty. Matching a numerical band alone does not establish that two fluxes have the same absorption convention. See [workflow](../SCIENTIFIC_WORKFLOW.md#5-historical-x-ray-evidence).

The 2RXS Fluxp and Gammap fields describe the same EXSAS power-law fit. Preserve Gammap and its reported error in the native row and set Γ = −Gammap under N(E) ∝ E^(−Γ). Older projections lacking the index retain their native flux. [2RXS catalogue fields](https://vizier.cfa.harvard.edu/cgi-bin/VizieR-3?-source=J/A%2BA/588/A103) · [2RXS processing](https://www.mpe.mpg.de/ROSAT/2RXS) · [EXSAS power-law convention](https://www.mpe.mpg.de/~wbecker/exsas/cts2flx/cts2flx.html)

### M3 scientific assessment

Use `ep-assessment-v1` for source-conditional energetics and evidence-tier ranking. Preserve luminosities, variability ratios and endpoint intervals with their input evidence. Combined endpoints have no joint confidence interpretation. Historical source links refer to individual provenance records, and flagged measurements require an attributed applicability review. A reviewed quiescent baseline enables an enhancement interpretation. An ordinary earlier detection supplies an epoch comparison.

Keep AGN host evidence independent of transient attribution. Use context-specific, human-reviewed flare populations and retain alternatives and ties. Printed dossiers include the original search status and recorded review history. Population thresholds require human approval before adoption. [Assessment methodology and use](M3_ASSESSMENT.md)

### M5.1 MCP provider composition

Use the normalized observation's resolved localization radius and the documented FK5 J2000 convention for candidate searches. Explicit positions declare their frame and an attributed radius. The same region feeds the catalogue and survey cones. ROSAT 2RXS accepts that cone through its existing VizieR query contract. HiLIGT and native eROSITA limits are at the centre. ROSMASTER is region-level pointing discovery with its own coverage outcome. A historical time filter returns unsupported for products without verified observation-level filtering.

The runnable GCN path uses bounded Circulars discovery. A published designation drives keyword search when available. Otherwise, use a seven-day submission window beginning at the EP observation timestamp, when known. A caller can supply an explicit query. Preserve its submission-time scope, completeness and provenance. Classic notices, Viewer and WXT snapshot workflows remain available through their existing adapters.

Default to synthetic EP and archive fixtures. Offline EP exports default to disconnected archives, with explicit opt-ins for synthetic archives or live public archives. No EP HTTP requests occur. Per-operation deadlines and archive outcomes preserve usable results from the rest of the dossier when a provider is unavailable. Detailed dossiers are retained in bounded, process-local MCP resources. [Service usage](../README.md)

### M5.2 authorized TDIC snapshot

Load one authorized quick-tool response per live provider context. Reuse the local EP provider interface for listing and lookup by SO identifier. Keep upstream open time boundaries and the latest-available processing selection. Use local paging for candidates and upstream cursors for the level-3 light-curve inventory. A WXT observation version lookup is tied to an observation and detector from the same snapshot.

Retain the reported quick-tool positional error in arcseconds. The inferred WXT band and confidence apply when WXT identity is present. Keep processing revision, API contract version and data release distinct. Live mode defaults to disconnected external archives. Use a pre-issued TDIC token and replace it by restarting the server or constructing a new provider context. [Verification and access scope](API_VERIFICATION.md#m52-live-provider)

### M5.2.1 WXT SO product evidence

Keep all returned SO rows and their original versions. The endpoint selects latest available telemetry by observation and CMOS. The adapter does not infer a preferred version or use Source ID as a detection key. Quarantine an upstream timestamp outside the requested open observation-start interval.

Use the notebook’s SO link fields as reference metadata. A successful GIF read establishes the availability and format of that preview at retrieval time. Keep numerical measurements separate from display plots. For a controlled WXT file require the SO’s observation, CMOS and exact selection revision. Preserve the file’s archive version independently and leave its association at observation/CMOS scope. Record the served media type and format from the file response, and verify archive size and MD5 when present. Apply the authorized endpoint’s access decision to each read. [Notebook and probe evidence](API_VERIFICATION.md#m521-authenticated-wxt-so-discovery-and-science-products)

### M5.3 end-to-end candidate investigation

Retain a dossier when the processed candidate lacks a usable localization or an attributed search radius. Record spatial operations as skipped or unavailable and run GCN independently if a designation or submission window is available. Keep positional triage separate from hypotheses about the transient, including for a single returned catalogue alternative.

In ranked associations and historical measurement groups, collapse exact repeated payloads with the same provider, release, native record and revision. For X-ray measurements also match the native field. Preserve the contributing provenance and raw query rows. Distinct bands, limits, detections, model variants and cross-catalogue evidence remain distinct.

Keep the standard historical investigation at the candidate position. An explicitly chosen catalogue alternative can receive one additional set of point queries, using the direction reported by association and preserving its epoch assumptions. Reuse centre results when the directions coincide. Counterpart-position limits are scoped to that direction and supply no automatic same-source attribution or variability ratio.

Serialize the scientific dossier canonically and hash those bytes for reproducibility. Keep workflow timing in the execution summary and preserve provider retrieval timestamps in the dossier. Repeated fixture replay uses stable query IDs. [Synthetic dossier](examples/sim-001-dossier.json)

## 2026-12-03 — Maintainer confirmation of WXT radius and candidate ID

The maintainer confirms a uniform WXT positional error of 210 arcsec and that the candidate field id is stable and can identify a candidate. This confirmation concerns candidate identity. The physical meaning of source_id remains unresolved. The radius confirmation supplies no containment probability. A legacy regression derives a different radius from an exported value. Preserve the original field and its provenance while resolving precedence for the scientific radius with the maintainer.

## 2026-12-03 — Maintainer confirmation of WXT localization and EP identity

Policy v2 adopts the mentor-confirmed WXT default of 210 arcsec (3.5 arcmin). Preserve the original `pos_err` and keep its converted value in `reported_radius_arcsec`. Native values use arcminutes. `NotebookQuickToolSO` retains its documented arcsecond representation. The earlier provisional containment value remains a separate inference.

EP `id` is the stable candidate-source key used for lookup. Retain its original type in the native payload. Preserve separately supplied `so_id`, TDIC association `source_id` and the observation `obs_id`. When a quick-tool record supplies its SO key through `id`, live product references retain that contract mapping. Physical `source_id` semantics remain unresolved. [Data contract](EP_DATA_CONTRACT.md)

### M6.2 numbered 3C cross-identifications

Accept exact numbered `3C` designations in counterpart grouping. The frozen observed cone contains independent SIMBAD and NED measurements of the same 3C 273 nucleus with that exact designation. The existing grouping preserves separately catalogued components and its same-provider conflict handling. [Benchmark evidence](scientific_validation/M6.2_COUNTERPART_VALIDATION.md#astrometry-and-ranking)

### M6.3 eRODat footprint response

Map the exact native response `{"error": "Position not in DE sky"}` to an empty `outside_release` outcome. The direct Cas A point-limit query returned this form, and the corrected live adapter replay retained its provenance without adding a measurement. Coverage here is scoped to the requested eROSITA-DE release. [Benchmark evidence](scientific_validation/M6.3_HISTORICAL_XRAY_VALIDATION.md#detection-timing-and-coverage-checks)

### M6.4 catalogue classification evidence

Treat the SIMBAD `LM*` code as the existing low-mass-star type. The independent TRAPPIST-1 literature identifies a low-mass star and the captured SIMBAD row reports that code. Preserve both `LIN` and `LINER` as evidence of low-ionization nuclear emission. A catalogue value alone leaves its ionizing source unresolved. Cited independent host diagnostics can establish AGN support, with separate evidence required for event attribution. The paired SIMBAD and NED NGC 404 records exercise the distinction. [Validation report](scientific_validation/M6.4_PHYSICAL_HYPOTHESIS_VALIDATION.md#evaluation)

### 2026-12-04 — EP dataset bands and product-link access

The general 0.01–6 keV EP range supplies no default measurement band. Apply explicitly attributed dataset or measurement bounds and retain the existing inferred WXT fallback where eligible. Keep statistic and absorption independently nullable.

Expose EP quick-look and TA JSON links with source-row provenance and unverified access. End the quick-look content read in the EP adapter. Preserve TA JSON in authorized offline validation only and retain catalogue dependence as unverified. Supersedes the runtime GIF retrieval decision in M5.2.1. [Field contract](EP_DATA_CONTRACT.md#product-links) · [TA schema probe](API_VERIFICATION.md#ta-json-schema-probe)

### M6.1.0–M6.1.1 metadata validity and scientific status

Use a separate local validation report for evidence status and input presence. Keep the existing provisional WXT policy available to analysis callers and show its inferences separately from measured values in the report. Preserve the adopted mentor-confirmed radius apart from the reported angular error and containment. Treat conflicting declared units or conventions as invalid for the affected projection, with the original representation retained. Keep the J2000 coordinate reference, coordinate epoch, UTC observation time, exposure and physical transient duration separately attributed. [Contract](EP_DATA_CONTRACT.md#m610m611-metadata-validation)

### M6.1.2–M6.1.3 EP reference availability and scope

Validate supplied links against the observed quick-look and documented TA JSON route shapes and compare scope keys with independently available record metadata. Retain original references and attribute derived TA links to the review-history page. HEAD availability describes only the anonymous response. TA schema inspection uses separately supplied captures with provenance. A review's source association can be historical, so disagreement with the current association leaves the relationship unresolved. [Quick-look validation](scientific_validation/M6.1_QUICK_LOOK_VALIDATION.md) · [Cross-product validation](scientific_validation/M6.1_CROSS_PRODUCT_VALIDATION.md)

### M6.1.4 optional authentication

Bind an opted-in live EP provider to one stdio connection and verify its account and WXT authorization before publishing protected metadata. Partition protected results from credential-free results. Terminal authorization loss discards the protected snapshot and results. Treat expiry as a known local cutoff or an upstream authorization rejection according to the evidence available. Use the existing local candidate operations for fallback and publish availability as a separate MCP resource. [Security policy](../SECURITY.md)

### M6.1.5 unified validation report

Publish the measurement report separately from the candidate dossier. Retain the underlying validation findings and use a normalized status index with pointers to them. A restricted or optional missing operation contributes to a partial result, and explicit metadata or linkage conflicts receive an inconsistent outcome. Hash the canonical report bytes with the captured provenance. [Report contract](scientific_validation/M6.1_VALIDATION_REPORT.md)
