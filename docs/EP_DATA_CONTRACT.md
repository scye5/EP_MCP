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

## WXT policy and TDIC mapping decisions

Policy v5 records the maintainer-confirmed 90% containment of reported WXT `pos_err`.
The 210 arcsec search radius carries no containment. Gaussian scoring requires
a reported radius with known units. Measurement-specific declarations take precedence.

The [TDIC OpenAPI](https://ep.bao.ac.cn/ep/openapi/openapi.json) time query selects
latest available detector revisions. An explicit ID missing from the snapshot
can resolve via `source_observation/{so_id}` within the same open interval and cone. Keep
the native `data` object and map `so_id` to the lookup identity and `obs_start` to
observation time. The quick-tool projection reports `pos_err` in arcseconds
after multiplying the stored arcminute value by 60 and rounding to three
decimal places. The SO detail and WXT incremental projections return the
stored arcminute value, verified by comparing identical SO IDs across all
three operations. Their tool responses label the original unit explicitly.
An export of quick-tool output needs the `NotebookQuickToolSO` serializer tag.
The TDIC unit check compares the returned measurements for the same SO. GCN
localization radii describe the individual notices and remain separately
attributed.
Incremental reads use ingestion time. Human decisions and historical reviews are
separate evidence. FXT measured-source radii use arcseconds. Preserve reported
flux errors without assigning a confidence, band or absorption model.

Version 5 retains 0.1–6.0 keV as the inferred WXT flux band when measurement-specific metadata is absent. The project adopts these bounds to cover the range represented in the tutorial snapshot. Verified band metadata takes precedence. Calculations that use the inferred band remain provisional.

## History projection and numerical products

### Decision log · Authorized TDIC history and numerical products

The [TDIC OpenAPI](https://ep.bao.ac.cn/ep/openapi/swagger) defines the following
read operations. They use the current session's authorization. Enable live WXT
candidate discovery for WXT tools and live observation access for FXT products.

| MCP tool | Operation and interpretation |
| --- | --- |
| `search_wxt_history` | `wxt_source_observations` with compact view, coordinates in degrees and radius in arcseconds. An optional timezone-aware cutoff selects strictly earlier starts. Count distinct observations separately from detection rows. An empty cone supplies no exposure or upper limit. |
| `get_ta_history` | `so/{id}/ta_records` by WXT SO ID. Keep review fields and native timestamps. Omit reviewer identifiers, contact details and free-text comments. Query `get_latest_ta_decisions` independently. |
| `get_ep_first_observation` | `source/{id}/get_first_obs_date` by source ID. The upstream cache may lag by 24 hours. Flare/burst branches may return the first matching tag. Physical onset remains unknown. |
| `get_ep_processed_product` | `science/observations/{instrument}/{obs_id}/products` followed by optional `science/products/{product_id}/content`. Restrict content to level 3 LC/PHA and supported background equivalents. |

For a manifest, pass instrument, 11-digit obs_id, detnam, version (FXT HLver)
and product_type. Preserve leading zeros. Repeat the same page selectors with
one returned product_id to read a numerical FITS page. The offset is zero-based,
the limit defaults to 32 and is capped at 256. Each request rereads the file.
Compare content_provenance.response_sha256 across pages. Preserve native time
reference, units and channel metadata. Product association stops at observation,
detector and version. A source-specific extraction or fit requires separate
evidence. Never transfer FITS error conventions or response energy bounds to
source-table flux errors or flux bands by association alone.

### Decision log · tdic-context-v1

The [TDIC OpenAPI](https://ep.bao.ac.cn/ep/openapi/swagger) documents the read
paths below. These are processed metadata operations. No observation package
or bulk download script is retrieved.

* `list_pipeline_no_match_history` queries `pipeline_no_match_history` for
  WXT/SY01 starts in [start_time, end_time). The project caps the unpaged
  window at 24 hours. A past pipeline flag can coexist with a later human
  classification. Preserve the SO and revision.
* `search_wxt_observations` queries `source/{source_id}/wxt_observations`
  or `wxt_observations_by_position` with levels=2. The latter is a field
  intersection. Count packages separately from distinct ObsIDs. The project
  requests at most 500 packages and reports truncation.
* `get_ep_measurement_history` and `vet_ep_candidate` use the same session
  context for a live candidate_id in the configured TDIC window. Enable live
  observation access for FXT. The dossier retains both TA history and the
  independent latest decision, WXT detail, earlier detections, first observation,
  separate FXT source and cone pages, and controlled product evidence. A local
  export or caller-supplied coordinate alone does not trigger this operation.

The project convention is a 210 arcsec J2000 search cone. Preserve rows outside
the cone for auditing. Each FXT route has a three-page budget of 500 rows per
page. Inspect gaps for incomplete pages. Count distinct fxt_so_id values across
routes before interpreting counts. A duplicate route supplies no independent
evidence. For FXT pointings, preserve the observed invalid pair (-999, -999)
separately with null coordinates. This handling is a project decision and
does not change the interpretation of other invalid coordinates.

Sample up to eight numerical rows from a unique LC or PHA in a complete
first manifest page for the WXT selector and one FXT selector. Use the earliest
returned FXT pointing at or after WXT observation start matching an in-cone
measurement by ObsID and detector. Break ties by ObsID and detector. Use its
archive version. Preserve product hashes, table units and error keywords.

The flux audit retains native values per response and array index. Band,
absorption, error definition and confidence remain nullable. Sub-band counts,
positional containment, PHA Poisson flags and external upper-limit conventions
cannot establish the definition of a TDIC catalogue flux. Context is available
for review and completeness checks. It does not alter hypothesis weights,
assign physical counterparts or override source-specific fit definitions.

### FXT catalogue links and FITS target coordinates

TDIC's measured FXT endpoint accepts a Source ID and emits it on every returned
detection record. In an authorized check, a detection far from the resolver's
Source position carried the same Source ID in an independent cone query and a
Source ID query. Store it as a reported catalogue link. Retain the FXT detection
ID, astrometry and angular distance for each row. The upstream assignment
method and the reason for individual inconsistent links remain unverified.

A controlled `product_id` identifies an archive file under a specific
observation, detector, level and archive selector. FITS LC/PHA pages also keep
the primary and binary-table target keywords when present. The dossier’s
`fxt_product_targets` lists angular distances for measured FXT rows with the
same ObsID and detector. These use the project’s J2000 convention and retain
the header’s declared frame. A target coordinate can differ from a published
fit or from a catalogue centroid. The interface still has no verified source
extraction or fit identifier.

GCN discovery prefers explicit published-format EP names. For the known
published events in `published_ep.py`, a unique Team discovery notice within
six hours and 210 arcsec supplies a search alias. The bounds are lookup
criteria and the result remains contextual evidence. The notice list contains
public discovery positions, UTC times and circular IDs. The query is limited to
the period from 12 hours before discovery through 14 days afterwards.

The ROSAT 2RXS query can fall back to the [HEASARC 2RXS catalogue](https://heasarc.gsfc.nasa.gov/W3Browse/rosat/rass2rxs.html)
when the VizieR catalogue is unavailable. HEASARC's returned detection values
are count rates. An incomplete fitted-flux supplement is reported separately
from the catalogue search result. The archive semaphore and provider execution
each have a bounded timeout. VizieR database errors are recorded as retryable.

### Public GCN WXT Notices

`search_ep_alerts` reads an operator-configured JSONL capture of the public
GCN WXT topic. The GCN trigger timestamp is used for inclusive time filtering.
A cone selects on the reported ICRS position after coordinate transformation.
An inclusive threshold compares exactly one of the reported dimensionless
GCN `image_snr` or `rate_snr` fields. A record missing a required filter field
is excluded and reported as a gap. Notice revisions and published localization
metadata remain in the result with per-line provenance. Empty results are
scoped to the capture.
[NASA GCN WXT mission documentation](https://gcn.nasa.gov/missions/einstein-probe) ·
[GCN statistics schema](https://gcn.nasa.gov/schema/v7.4.0/gcn/notices/core/Statistics.schema.json)

### Published FXT follow-up reports

The public alert lookup preserves reported coordinates with a null frame when a
publication supplies no reference frame. It accepts the original decimal
position followed by a sexagesimal restatement when associating the adjacent
radius. Containment probability and the reported error qualifier, including
the treatment of systematic uncertainty, belong to that localization. The
follow-up observation start is separate from the trigger and issue times.
A timestamp without a time zone or scale is preserved as written. An explicit
net exposure keeps its reported unit. A detection claim or confidence interval
supplies no numerical detection significance.
[EP Team report 36129](https://gcn.nasa.gov/circulars/36129)

The published alert parser accepts frame-labeled coordinates on consecutive RA
and Dec lines and decimal pairs with a common frame label. A unitless pair
requires an explicit frame label. Radius qualifiers can precede the confidence
parenthesis. UTC at the start of a compound parenthesis applies to the
observation timestamp. The reported signal-to-noise ratio is exposed as
signal_to_noise in dimensionless units and retains an approximation marker.
Only an explicitly labeled net exposure populates net_exposure.
[EP Team GCN 37848](https://gcn.nasa.gov/circulars/37848) ·
[GCN 45522](https://gcn.nasa.gov/circulars/45522) ·
[GCN 45754](https://gcn.nasa.gov/circulars/45754)

### TDIC resolver and response products

resolve_ep_target preserves the Source ID and coordinates returned by the
documented TDIC name resolver. Proposal targets and coordinate-only matches
remain separate, and an unreported coordinate frame remains null. A resolver
match supplies a catalogue association and does not establish physical identity.

get_ep_product_metadata resolves one opaque product_id with the session's
authorization and verifies the archive selector and controlled content URL.
The API returns metadata and makes no content request. Use the manifest again
when TDIC reports a stale selection.

get_ep_processed_product supports level-3 ARF and RMF. Its response section
keeps declared FITS identity and selected OGIP header keywords. Incident
ENERG_LO/ENERG_HI intervals and RMF EBOUNDS channel intervals are separate.
The summary carries native keV bounds and bin counts with instrument_response_only
scope. It does not populate any source flux band or uncertainty.
[TDIC OpenAPI](https://ep.bao.ac.cn/ep/openapi/swagger) ·
[OGIP response file format](https://heasarc.gsfc.nasa.gov/docs/heasarc/caldb/docs/memos/cal_gen_92_002/old/cal_gen_92_002.pdf)

### Response evidence in candidate vetting

Live vetting uses a reported EP name or the existing public discovery notice
alias for TDIC name resolution. The resolved Source ID is compared to the
candidate's Source ID. It does not replace the candidate identity.

For the existing sampled FXT follow-up selector, vetting reads level-3 LC, PHA,
ARF and RMF. It resolves each selected product ID and checks that its metadata
agrees with the manifest before sampling content. The spectral audit compares
PHA and response ObsID, detector, level, HLver and any mutually reported archive
version. PHA ANCRFILE and RESPFILE are checked independently. An exact archive
filename match supplies explicit file-reference evidence when selectors agree.
Absent, different or unverified references remain distinguishable. This check
does not verify an extraction region, establish a flux fit, or transfer an
instrument response range to a source flux. Only the already selected FXT
pointing is sampled.
[OGIP PHA format](https://heasarc.gsfc.nasa.gov/docs/heasarc/ofwg/docs/spectra/ogip_92_007.pdf)

### FXT response observing modes

The spectral audit retains the PHA mode from DATAMODE and the response mode
from DATAMODE or CALDB boundary cards such as CBD10001=DATAMODE(LW), with the
original values and HDU labels. An explicit mismatch between verified products
marks a mode conflict even if archive selectors or filename references agree.
Multiple declarations are reported as ambiguous. Missing mode declarations
remain unknown. A mode match alone leaves fit compatibility and source
extraction unverified. No raw observations are processed or responses
generated by the assessment.
[EP-FXT Users Guide v2.0](https://epfxt.ihep.ac.cn/docs/fxtsoft/v2.0/downloads/FXT_Users_Guide_v2.0.pdf#page=61)

### Declared FXT calibration compatibility

The selected PHA and RMF audit compares declared detector, native FILTER and
GRADE independently. CALDB FILTER boundary codes remain separate. The
comparison does not translate a boundary code such as FILTER(0) to an
observation keyword such as FILTER=01. The validity audit displays explicit
CALDB start and end dates and compares calendar dates only. A missing boundary
or same-day boundary yields unknown. An axis or a filename supplies no
validity interval. These checks add evidence to the mode and file-reference
audit without selecting a replacement matrix or assigning a source flux band.
[EP-FXT Users Guide v2.0](https://epfxt.ihep.ac.cn/docs/fxtsoft/v2.0/downloads/FXT_Users_Guide_v2.0.pdf#page=61)
