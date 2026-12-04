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
| `records` | SO review-history link. Preserve the original link and use the documented SO route for a separate TA JSON reference when the SO key can be matched. |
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

When a candidate record supplies `so_id` separately, store it as `identity.so_id`. Use `identity.id` to retrieve candidates. `identity.source_id` carries TDIC's association key, and `identity.obs_id` carries the observation key. Product references use the explicit SO identifier when supplied and use `NotebookQuickToolSO.id` as the contract's SO key otherwise. Preserve the original identifier values and JSON types in `provenance.payload` and the processing revision in `pipeline.version`. A stable key allows comparisons across snapshots. Multiple rows with that key in one snapshot still require disambiguation.

## Resolution and provenance

Use the versioned policy in [scientific_defaults.yaml](../config/scientific_defaults.yaml). Confirmed conventions cover equatorial J2000, angular coordinates in degrees, UTC observation times, flux in erg cm^-2 s^-1 and the percentile scale. Record the native coordinate reference before any documented transformation to the internal ICRS model.

Policy v2 sets `localization.radius_arcsec` to the mentor-confirmed WXT default of **210 arcseconds (3.5 arcminutes)**. The original `pos_err` and its representation remain available as `provenance.payload.pos_err` and `metadata.native_pos_err_unit`. `localization.reported_radius_arcsec` preserves the converted value with separate provenance when the unit is known. For non-WXT or unknown instruments, an available reported conversion continues to supply `localization.radius_arcsec`. For positively identified WXT measurements with missing metadata, containment 0.90 and flux band 0.5–4.0 keV remain separate, inferred policy values. Verified measurement metadata takes precedence over the inferred value of that attribute. Leave missing metadata unknown for SY01 or unidentified instruments. Preserve unresolved flux statistic, absorption, physical duration, physical meaning of `source_id`, historical metric definitions and numerical light-curve format/access as null. [Measurement validation](scientific_validation/EP_MEASUREMENT_VALIDATION.md)

Keep one field-level provenance entry per normalized value, including the target field, original locator and lexical value, serializer/operation, source record, release/revision, retrieval UTC and evidence ID or permitted payload digest. Record units and verification status separately for each attribute. Identify synthetic fixtures and mocks explicitly. An offline file also needs origin and release information before scientific use.

Mark verified semantics and the adopted WXT radius **confirmed**, provisional policy defaults **inferred**, calculations **derived**, and unsupported meanings **unknown**. For derived quantities retain input field references, transformation, policy version and all inherited assumptions. Conversion of a reported error to arcseconds multiplies by 60 only when the input unit resolves to arcminutes. The adopted radius has its own policy provenance and leaves its measurement-specific containment open.

Keep partial coordinates in the native record until both validate. Reject nonfinite numerical projections and flag invalid input while preserving the original. Keep missing values distinct from measured zero. Upper limits, nondetection, no coverage, unsupported operations and unavailable providers each need explicit evidence. Empty arrays alone establish no sensitivity or physical classification.

## Dataset-dependent flux bands

The mentor confirms **0.01–6 keV** as the general EP flux energy range. The energy boundaries for a flux measurement come from its dataset or measurement metadata. The project does not use the general range as a default band or impose it as a validation bound.

Supply an attributed, increasing pair in keV using `MeasurementMetadata.flux_energy_band_kev` and `evidence`. The optional top-level `measurement_metadata` in an offline JSON export applies to all rows in that export. The table loader and Python live provider accept the same optional metadata for a dataset or snapshot that shares those attributes. Individual normalization calls can supply measurement-specific metadata. The pinned quick-tool serializer declares no band fields. Unmapped native fields remain in the original payload.

Explicit bounds take precedence over the existing inferred 0.5–4.0 keV WXT policy. For SY01 and unidentified instruments the band remains null when no verified bounds are available. Flux statistic and absorption convention remain independently nullable and resolve only when explicitly supplied.

## M6.1.0–M6.1.1 metadata validation

`ep_mcp.services.measurement_validation.validate_ep_metadata(row, context, measurement=None)` validates local `SourceObservation` input with the packaged policy. Pass optional `MeasurementMetadata` or a JSON-compatible sidecar with an `evidence` string. `validate_observation_metadata(observation)` audits an existing fixture, offline or live snapshot using its retained row, source context, field locators and payload digest. The report has its own versioned schema. Candidate tools and dossier calculations continue to use the existing `Observation` schema.

Report findings distinguish `confirmed`, `mentor_confirmed`, `inferred`, `unresolved`, `invalid` and `derived` values. An inferred band or containment probability appears in `inferred_value` with a null measured `value`. The mentor-confirmed 210 arcsec adopted WXT radius has its own finding. The reported radius is derived from a present `pos_err` in its established native unit. Missing, explicit null, blank and present input states have separate representations. The native payload retains numeric strings, original timestamps and identifier types. A missing candidate key leaves lookup unresolved, while invalid identifiers are flagged. Candidate, SO, source and observation keys can coincide lexically and remain separate.

When explicitly supplied, the local sidecar also accepts `coordinate_reference`, `coordinate_epoch` using the `Epoch` schema, `flux_unit`, `exposure_unit`, `observation_time_scale`, `pos_err_confidence_definition` and `physical_duration` in seconds. These are local metadata inputs. The J2000 reference convention leaves an observation-specific coordinate epoch unresolved. Flux and exposure units are checked against the established scales. A declared incompatible unit, coordinate reference, or time scale leaves the affected canonical measurement unset and its native representation available for review. UTC normalization preserves the original timestamp and flags invalid calendar times or malformed offsets. Physical duration remains separate from exposure.

## Product links

`get_ep_candidate` and the detailed dossier carry reference metadata in `products`. Each reference includes the upstream field, product type, original URL, observation ID, detector, version, native candidate/SO/source IDs, access status and provenance. The observed TDIC quick-look paths encode the observation, detector and product revision. If those keys differ from the row, the product reference retains the link's scope and the observation retains its own scope and a provenance issue. References for different versions are retained with their respective rows. A supplied URL has `unverified` access status. An absent, null or blank link has no canonical reference, and the provider's reference listing reports it as `missing`. The native payload distinguishes all three inputs. A URL alone does not establish product availability.

Image quick looks support visual localization inspection. Light-curve and spectrum quick looks support qualitative temporal and spectral inspection, respectively. The MCP interfaces return URLs without requesting their contents. The server derives no numerical flux, spectral parameter, variability significance or other measurement from rendered plots.

Standalone reference validation accepts a local `Observation` and an optional separately captured `TAReviewHistory`. It checks scope consistency locally and can perform anonymous HEAD availability checks on recognized URLs when requested. A supplied original JSON reference takes precedence over a derived TA link, including when the original fails validation. [Quick-look validation](scientific_validation/M6.1_QUICK_LOOK_VALIDATION.md) · [Cross-product validation](scientific_validation/M6.1_CROSS_PRODUCT_VALIDATION.md)

## TA review history

The HTML review page and the TA JSON endpoint are distinct. The product link to JSON preserves a supplied JSON URL. When the row contains a matching TDIC review-history page, the provider can construct the documented SO-specific JSON URL and cite the original `records` field as its source. It leaves access unverified and never fetches the response through MCP.

The offline `TARecord` and `TAReviewHistory` schemas support separately authorized captures. Preserve native `id` (review record), `src_id` (source as recorded by that review) and `ta_id` (reviewer). The enclosing capture identifies its SO, candidate, observation and candidate-row source association separately. Preserve `src_type`, `category`, `classification`, `simbad_name`, `ref_flux`, `update_date`, `comments`, `tags`, `ta` and additional JSON keys with their explicit nulls. Use `model_dump(exclude_unset=True)` to retain the distinction between absent and present-null fields. The native reference flux keeps its supplied representation. The timestamp keeps its original timezone-free string.

TA labels are supplementary review evidence. They may incorporate SIMBAD or other catalogue information. Keep the source and capture provenance with the review, and leave catalogue independence unverified. TA review records contribute no independent counterpart or classification support in the current workflow. [Observed TA schema and access scope](API_VERIFICATION.md#ta-json-schema-probe)

## M1.1 native spreadsheet contract

Use `ep_mcp.adapters.table.load_table(path, context, resolver)` for local UTF-8 CSV (including BOM) or Excel XLSX. The loader recognizes workbook content regardless of the filename extension. Supply the source context, release or local snapshot identifier, time of retrieval, and an explicit synthetic flag. Select a worksheet with `sheet=` for multi-sheet workbooks. The returned list contains one canonical Observation per populated row in file order.

The SO key is `identity.id` within this dataset. Use `duplicate_ids(rows)` to identify keys with identical native payloads or conflicts, including revision differences. Retain each row for review. Association IDs can repeat across detections. Text identifiers retain leading zeros. Numeric Excel identifiers become decimal strings without reconstructed padding. `pipeline.version` retains the record revision. Classification type is open text, including observed `no_match`.

For `tags`, `ai_params`, `ai_quicklook_alert` and `agent_analysis`, the canonical field holds decoded JSON-compatible data. Invalid serializations yield a null canonical field and a field-level provenance issue. Raw text remains available in `provenance.payload`. Blank cells project to null. Excel datetime cells are represented by ISO strings in the native payload before applying UTC in the canonical timestamp.

Each populated image, light-curve, spectrum or PDF column becomes a ProductReference under its original field name in `products`. Older string inputs and the earlier `field` and `url` objects remain readable. The two light-curve roles remain distinct. The original strings, including identification and SO page links, are retained in the native payload. [Observed SO links and separate controlled archive files](API_VERIFICATION.md#m521-authenticated-wxt-so-discovery-and-science-products)

Spreadsheet observations carry `provenance.table` with the filename, SHA-256 of the exact file, worksheet (null for CSV), and one-based table row including the header. The existing field locators and row payload digest link canonical values to individual cells. The original workbook is authoritative for Excel formatting and serialized cell storage.
