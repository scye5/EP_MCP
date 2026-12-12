# EP processed detection contract 

A SourceObservation (SO) is a detection in an observation. Use the operation and serializer to select the mapping. The pinned TDIC 0.1.0 contract defines a quick-tool projection with 17 named properties and permits additional properties. The [DSH v1.2 field inventory](../contracts/ep-source-observation-inventory-v1.2.json) records 45 columns observed in offline exports reviewed on 2026-11-22. Its scope is that export revision. Database column membership and future payload completeness remain unverified. Preserve additional authorized fields verbatim until mapped.

## NotebookQuickToolSO

All 17 names below appear in the v1.2 inventory. The export reports digit strings for detection and source IDs and numeric flux, while the schema specifies integer IDs and display-string flux. Preserve the source representation. The native WXT policy adopts arcminutes for `pos_err`. The pinned quick-tool serializer specifies arcseconds. Where the representation is ambiguous, preserve the reported value and leave its converted value unknown until its unit is resolved.

Each row gives the exact property under `#/components/schemas/NotebookQuickToolSO/properties` and the intended normalized use. The schema has no required-property list. An absent property and an explicit null must remain distinguishable in the native record.

| Property         | Normalized use and validation                                                                                                                                        |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`             | A stable candidate-source key, normalized to `identity.id` for lookup. Preserve the original type and value. The quick-tool contract uses this field for its SO key. |
| `source_id`      | Nullable current TDIC association ID, preserve separately from detection ID.                                                                                         |
| `obs_id`         | Observation identifier string, preserve leading zeros.                                                                                                               |
| `detnam`         | Retain detector/CMOS name. Instrument requires independent evidence.                                                                                                 |
| `version`        | Detection processing revision, preserve text.                                                                                                                        |
| `ra`             | Rounded equatorial J2000 longitude in degrees, finite in [0,360).                                                                                                    |
| `dec`            | Rounded equatorial J2000 latitude in degrees, finite in [−90,90].                                                                                                    |
| `pos_err`        | Display error in arcseconds, already multiplied by 60 and rounded to three decimals upstream. Preserve shape and components as unknown pending verification.         |
| `obs_time`       | Observation start in UTC by project convention. Preserve offset-free string and precision. Physical onset remains unknown.                                           |
| `exp_time`       | Exposure seconds, rounded to three decimals. Preserve zero. Physical duration is separate.                                                                           |
| `flux`           | Nullable scientific-notation display string, retain lexical value alongside finite parsed energy flux. Preserve signed estimates.                                    |
| `significance`   | Rounded detection significance. Retain native value, distribution and sigma convention unknown.                                                                      |
| `classification` | Quick-tool review classification text. Preserve as review evidence.                                                                                                  |
| `type`           | Current identification type text. Preserve original vocabulary.                                                                                                      |
| `ep_name`        | Current identification name. Retain as an attributed alias.                                                                                                          |
| `records`        | SO review-history link. Preserve the original link and use the documented SO route for a separate TA JSON reference when the SO key can be matched.                  |
| `url`            | SO page link. Store reference subject to release policy.                                                                                                             |

## Native export fields outside the named quick-tool projection

These 28 columns appear in section 4 of the inventory. The serializer permits extra keys. Their presence, type and nullability in future responses require verification. CSV blanks retain their original representation and carry no detection or coverage meaning.

| Native field          | Normalized use                                                                                                                               |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `frac_flux`           | Historical flux percentile in [0,100], inclusive. Preserve zero and 100. Distribution, reference interval and population remain unknown.     |
| `known_flux`          | Preserve native value. Historical baseline definition and comparability remain unknown.                                                      |
| `ratio_flux`          | Preserve native value. Numerator, denominator and selection remain unknown.                                                                  |
| `src_name`            | Preserve observation/detector source label as an alias.                                                                                      |
| `index_in_det`        | Preserve image-local detection index with observation and detector.                                                                          |
| `wxt_name`            | Preserve optional WXT alias, including an empty export cell.                                                                                 |
| `r_ra`                | Reference longitude in degrees. Preserve independently of the detection position.                                                            |
| `r_dec`               | Reference latitude in degrees. Reference source identity remains unknown.                                                                    |
| `r_sep`               | Reported reference separation in arcseconds. Record inputs separately for any recomputed separation.                                         |
| `in_outburst`         | Preserve upstream Boolean review flag. Physical state requires independent evidence.                                                         |
| `first_wxt_detection` | Preserve upstream first-detection flag with its release context.                                                                             |
| `category`            | Retain upstream category vocabulary as attributed review evidence.                                                                           |
| `ai_classification`   | Retain model output and available model provenance.                                                                                          |
| `tags`                | Preserve native labels and CSV list representation. Do not execute serialized text.                                                          |
| `trigger`             | Retain trigger or data-origin channel.                                                                                                       |
| `ai_prob`             | Preserve upstream score paired with AI classification. Calibration remains unknown.                                                          |
| `simbad_name`         | Retain proposed association label and its provenance. Match radius remains unknown.                                                          |
| `simbad_edited`       | Retain upstream edit flag alongside the association label.                                                                                   |
| `image_url`           | Store the image preview reference. The notebook example served a GIF.                                                                        |
| `lc_url`              | Store light-curve resource reference. Numerical format and access remain unknown.                                                            |
| `light_curve_url`     | Store the light-curve preview reference separately from `lc_url`. The notebook example served a GIF.                                         |
| `pdf_url`             | Store detection report reference.                                                                                                            |
| `spectrum_url`        | Store the spectrum preview reference. The notebook example served a GIF. Numerical spectrum format and access require separate verification. |
| `comments`            | Preserve authorized review text as data, including blanks.                                                                                   |
| `ta_name`             | Preserve authorized human or pipeline attribution with release controls.                                                                     |
| `agent_analysis`      | Preserve upstream structured review output and original serialization.                                                                       |
| `ai_quicklook_alert`  | Retain upstream quick-look alert metadata as review evidence.                                                                                |
| `ai_params`           | Preserve optional model parameters and their original serialization.                                                                         |

## WXT energy-band policy

Version 4 of the scientific defaults uses 0.1–6.0 keV as the inferred WXT flux band when measurement-specific metadata is absent. The project adopts these bounds to cover the range represented in the tutorial snapshot. Verified band metadata takes precedence. Calculations that use the inferred band remain provisional.
