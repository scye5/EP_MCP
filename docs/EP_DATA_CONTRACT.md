# EP processed detection contract (M0–M1.1)

A SourceObservation (SO) is a detection in an observation. Use the operation and serializer to select the mapping. The pinned TDIC 0.1.0 contract defines a quick-tool projection with 17 named properties and permits additional properties. The [DSH v1.2 field inventory](../contracts/ep-source-observation-inventory-v1.2.json) records 45 columns observed in offline exports reviewed on 2026-11-22. Its scope is that export revision. Database column membership and future payload completeness remain unverified. Preserve additional authorized fields verbatim until mapped.

## NotebookQuickToolSO

All 17 names below appear in the v1.2 inventory. The export reports digit strings for detection and source IDs and numeric flux, while the schema specifies integer IDs and display-string flux. Preserve the source representation. The maintainer confirmed arcminutes for existing native WXT `pos_err`. The pinned quick-tool serializer specifies arcseconds. Where the representation is ambiguous, preserve the reported value and leave its converted value unknown until its unit is resolved.

Each row gives the exact property under `#/components/schemas/NotebookQuickToolSO/properties` and the intended normalized use. The schema has no required-property list. An absent property and an explicit null must remain distinguishable in the native record.

| Property | Normalized use and validation |
|---|---|
| `id` | Mentor-confirmed stable candidate-source key, normalized to `identity.id` for lookup. Preserve the original type and value. The quick-tool contract uses this field for its SO key. |
| `source_id` | Nullable current TDIC association ID, preserve separately from detection ID. |
| `obs_id` | Observation identifier string, preserve leading zeros. |
| `detnam` | Retain detector/CMOS name. Instrument requires independent evidence. |
| `version` | Detection processing revision, preserve text. |
| `ra` | Rounded equatorial J2000 longitude in degrees, finite in [0,360). |
| `dec` | Rounded equatorial J2000 latitude in degrees, finite in [−90,90]. |
| `pos_err` | Display error in arcseconds, already multiplied by 60 and rounded to three decimals upstream. Preserve shape and components as unknown pending verification. |
| `obs_time` | Observation start in UTC by project convention. Preserve offset-free string and precision. Physical onset remains unknown. |
| `exp_time` | Exposure seconds, rounded to three decimals. Preserve zero. Physical duration is separate. |
| `flux` | Nullable scientific-notation display string, retain lexical value alongside finite parsed energy flux. Preserve signed estimates. |
| `significance` | Rounded detection significance. Retain native value, distribution and sigma convention unknown. |
| `classification` | Quick-tool review classification text. Preserve as review evidence. |
| `type` | Current identification type text. Preserve original vocabulary. |
| `ep_name` | Current identification name. Retain as an attributed alias. |
| `records` | Identification-record link. Store reference only. |
| `url` | SO page link. Store reference subject to release policy. |

## Native export fields outside the named quick-tool projection

These 28 columns appear in section 4 of the inventory. The serializer permits extra keys. Their presence, type and nullability in future responses require verification. CSV blanks retain their original representation and carry no detection or coverage meaning.

| Native field | Normalized use |
|---|---|
| `frac_flux` | Confirmed historical flux percentile in [0,100], inclusive. Preserve zero and 100. Distribution, reference interval and population remain unknown. |
| `known_flux` | Preserve native value. Historical baseline definition and comparability remain unknown. |
| `ratio_flux` | Preserve native value. Numerator, denominator and selection remain unknown. |
| `src_name` | Preserve observation/detector source label as an alias. |
| `index_in_det` | Preserve image-local detection index with observation and detector. |
| `wxt_name` | Preserve optional WXT alias, including an empty export cell. |
| `r_ra` | Reference longitude in degrees. Preserve independently of the detection position. |
| `r_dec` | Reference latitude in degrees. Reference source identity remains unknown. |
| `r_sep` | Reported reference separation in arcseconds. Record inputs separately for any recomputed separation. |
| `in_outburst` | Preserve upstream Boolean review flag. Physical state requires independent evidence. |
| `first_wxt_detection` | Preserve upstream first-detection flag with its release context. |
| `category` | Retain upstream category vocabulary as attributed review evidence. |
| `ai_classification` | Retain model output and available model provenance. |
| `tags` | Preserve native labels and CSV list representation. Do not execute serialized text. |
| `trigger` | Retain trigger or data-origin channel. |
| `ai_prob` | Preserve upstream score paired with AI classification. Calibration remains unknown. |
| `simbad_name` | Retain proposed association label and its provenance. Match radius remains unknown. |
| `simbad_edited` | Retain upstream edit flag alongside the association label. |
| `image_url` | Store the image preview reference. The notebook example served a GIF. |
| `lc_url` | Store light-curve resource reference. Numerical format and access remain unknown. |
| `light_curve_url` | Store the light-curve preview reference separately from `lc_url`. The notebook example served a GIF. |
| `pdf_url` | Store detection report reference. |
| `spectrum_url` | Store the spectrum preview reference. The notebook example served a GIF. Numerical spectrum format and access require separate verification. |
| `comments` | Preserve authorized review text as data, including blanks. |
| `ta_name` | Preserve authorized human or pipeline attribution with release controls. |
| `agent_analysis` | Preserve upstream structured review output and original serialization. |
| `ai_quicklook_alert` | Retain upstream quick-look alert metadata as review evidence. |
| `ai_params` | Preserve optional model parameters and their original serialization. |

The historical metric semantics follow AGENTS.md. Their presence in any particular HTTP response requires verification. The legacy triage description names internal selection quantities. Equating those quantities with these fields would require independent evidence.

## History projection

The separate `NotebookHistorySO` schema shares ra, dec, detnam, index_in_det, obs_id, source_id, trigger and version by name. Its `so_id` identifies the SourceObservation and `obs_start` encodes observation start with UTC offset. Its `current_type` comes from the latest TA record. Preserve that selection context when comparing type labels. Instrument and status are history fields outside the 45-column export. Legacy list descriptions do not declare a complete row schema.

When a candidate record supplies `so_id` separately, store it as `identity.so_id`. Use `identity.id` to retrieve candidates. `identity.source_id` carries TDIC's association key, and `identity.obs_id` carries the observation key. The live product references use the explicit SO identifier when supplied and use `NotebookQuickToolSO.id` as the contract's SO key otherwise. Preserve the original identifier values and JSON types in `provenance.payload` and the processing revision in `pipeline.version`. A stable key allows comparisons across snapshots. Multiple rows with that key in one snapshot still require disambiguation.

## Resolution and provenance

Use the versioned policy in [scientific_defaults.yaml](../config/scientific_defaults.yaml). Confirmed conventions cover equatorial J2000, angular coordinates in degrees, UTC observation times, flux in erg cm^-2 s^-1 and the percentile scale. Record the native coordinate reference before any documented transformation to the internal ICRS model.

Policy v2 sets `localization.radius_arcsec` to the mentor-confirmed WXT default of **210 arcseconds (3.5 arcminutes)**. The original `pos_err` and its representation remain available as `provenance.payload.pos_err` and `metadata.native_pos_err_unit`. `localization.reported_radius_arcsec` preserves the converted value with separate provenance when the unit is known. For non-WXT or unknown instruments, an available reported conversion continues to supply `localization.radius_arcsec`. For positively identified WXT measurements with missing metadata, containment 0.90 and flux band 0.5–4.0 keV remain separate, inferred policy values. Verified measurement metadata takes precedence over the inferred value of that attribute. Leave missing metadata unknown for SY01 or unidentified instruments. Preserve unresolved flux statistic, absorption, physical duration, physical meaning of `source_id`, historical metric definitions and numerical light-curve format/access as null. [Measurement validation](scientific_validation/EP_MEASUREMENT_VALIDATION.md)

Keep one field-level provenance entry per normalized value, including the target field, original locator and lexical value, serializer/operation, source record, release/revision, retrieval UTC and evidence ID or permitted payload digest. Record units and verification status separately for each attribute. Identify synthetic fixtures and mocks explicitly. An offline file also needs origin and release information before scientific use.

Mark verified semantics and the adopted WXT radius **confirmed**, provisional policy defaults **inferred**, calculations **derived**, and unsupported meanings **unknown**. For derived quantities retain input field references, transformation, policy version and all inherited assumptions. Conversion of a reported error to arcseconds multiplies by 60 only when the input unit resolves to arcminutes. The adopted radius has its own policy provenance and leaves its measurement-specific containment open.

Keep partial coordinates in the native record until both validate. Reject nonfinite numerical projections and flag invalid input while preserving the original. Keep missing values distinct from measured zero. Upper limits, nondetection, no coverage, unsupported operations and unavailable providers each need explicit evidence. Empty arrays alone establish no sensitivity or physical classification.

## M1.1 native spreadsheet contract

Use `ep_mcp.adapters.table.load_table(path, context, resolver)` for local UTF-8 CSV (including BOM) or Excel XLSX. The loader recognizes workbook content regardless of the filename extension. Supply the source context, release or local snapshot identifier, time of retrieval, and an explicit synthetic flag. Select a worksheet with `sheet=` for multi-sheet workbooks. The returned list contains one canonical Observation per populated row in file order.

The SO key is `identity.id` within this dataset. Use `duplicate_ids(rows)` to identify keys with identical native payloads or conflicts, including revision differences. Retain each row for review. Association IDs can repeat across detections. Text identifiers retain leading zeros. Numeric Excel identifiers become decimal strings without reconstructed padding. `pipeline.version` retains the record revision. Classification type is open text, including observed `no_match`.

For `tags`, `ai_params`, `ai_quicklook_alert` and `agent_analysis`, the canonical field holds decoded JSON-compatible data. Invalid serializations yield a null canonical field and a field-level provenance issue. Raw text remains available in `provenance.payload`. Blank cells project to null. Excel datetime cells are represented by ISO strings in the native payload before applying UTC in the canonical timestamp.

Each populated image, light-curve, spectrum or PDF column becomes a ProductReference under its original field name in `products`. Its `field` identifies the upstream role and its `url` preserves the reference text. Older string inputs to these product fields remain readable. The two light-curve roles remain independent. The original strings, including identification and SO page links, are retained in the native payload. [Observed SO links and separate controlled archive files](API_VERIFICATION.md#m521-authenticated-wxt-so-discovery-and-science-products)

Spreadsheet observations carry `provenance.table` with the filename, SHA-256 of the exact file, worksheet (null for CSV), and one-based table row including the header. The existing field locators and row payload digest link canonical values to individual cells. The original workbook is authoritative for Excel formatting and serialized cell storage.
