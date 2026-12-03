# Benchmark dataset

The frozen seed release `ep-m6-synthetic-controls` version `0.1.0` has **11 synthetic cases and 27 reference labels**. Each case describes its deliberately constructed inputs and each label points back to that construction. These cases exercise the validation framework and numerical reference conventions. No observed counterpart, classification or archive limit is admitted to the benchmark in M6.0.

| Artifact | Use |
|---|---|
| [Manifest](benchmark-manifest.json) | Canonical case IDs, categories, origin, partition, grouping and input locations. The SHA-256 entries pin the recipe and reference-label files. |
| [Manifest schema](benchmark-manifest.schema.json) | Draft 2020-12 structure for synthetic and future observed benchmark releases, including artifact access and partition restrictions. |
| [Synthetic recipes](synthetic-recipes.json) | Small declarative control inputs. They are independent test specifications, not TDIC payloads or archived observations. |
| [Synthetic reference labels](synthetic-reference-labels.json) | Stipulated identities and classifications, unresolved facts and separately calculated quantities. |
| [Reference-label schema](reference-label.schema.json) | Reference value, scope, adjudication and source requirements. |

## Categories and planned observed strata

| Category | Seed case | Independent evidence needed before admitting observed cases |
|---|---|---|
| Known astrophysical counterparts | `synthetic-known-counterpart` places the injected counterpart and a distractor at equal offsets. | Independently localized follow-up with a documented association and source ID crosswalk. Deliberately include nearby distractors and high-motion cases. |
| Ambiguous associations | `synthetic-ambiguous-association` has two admissible injected alternatives. | Independent support for the admissible alternatives, localization/epoch scope, and documented reasons identity remains open. |
| Negative and incomplete evidence | `synthetic-negative-control` defines a complete empty synthetic population. `synthetic-incomplete-search` withholds one provider. | Separately review bounded negative controls with a catalogued population and stated sensitivity or completeness, and cases with unavailable providers or unresolvable truth. Archive absence alone yields no verified negative. |
| EP metadata and Gaia astrometry | `synthetic-ep-metadata` compares two representations. `synthetic-gaia-motion` separates motion, covariance and stipulated distance quantiles. | Authoritative paired EP representations for the same SO/revision and original Gaia astrometry/distance records. Use external positions or distances for physical validation. |
| Known stellar flares | `synthetic-stellar-flare` has injected origin and signed excess in observed bins. | An independently attributed flare, published processed light curve or reviewed flux and baseline, usable distance and explicit band, absorption, exposure and time units. Include crowded fields, compact binaries and incomplete bins. |
| Known AGNs | `synthetic-agn-host-only` has host spectroscopy and unknown event origin. `synthetic-agn-event` also supplies an independent injected event diagnostic. | Separate evidence for the host and for the event. Retain inactive or unresolved host controls and competing event origins. |
| Historical detections | `synthetic-historical-detection` has an attributed earlier detection with an in-band conversion. | Exact published source/observation/release and independent extraction of quantity, flux or rate, epoch, band, uncertainty and model. Verify source attribution apart from positional proximity. |
| Historical upper limits | `synthetic-historical-upper-limit` supplies an earlier comparable point limit and a conditional ratio bound. | Independently recorded query or native table and verified position, footprint, time, exposure, confidence and spectral/background model. Include outside-footprint and non-comparable controls in separate strata. |

Candidate leads from prior archive exercises, such as 3C 273, Centaurus A and Proxima Centauri, require new independent extraction and scoped review before they can become reference cases. A previous service response is a baseline for replay only. In particular, the SO 3181393 exercise did not determine a counterpart. [Prior verification](../DEVELOPMENT_STATUS.md) · [SO 3181393 dossier](../SO_3181393_DOSSIER.md)

## Admission, partitioning and releases

Each case has a durable benchmark ID and a grouping ID. Reprocessed copies, related events from the same physical system, and versions of shared archive evidence belong to one group. Freeze group assignments before selecting options or inspecting evaluation outcomes. Observed cases use a development or holdout partition; synthetic controls stay in their own partition. Keep known-source leads, synthetic controls and unresolved observations distinct in reports and denominators.

Store processed candidate and archive snapshots separately from independent reference labels. Pin authorized inputs by the exact bytes, revision, source locator, and retrieval timestamp where applicable. Restricted artifacts stay in owner-approved storage; use references and access scope without embedding secrets or private records. Maintain the release and policy context across provider reprocessing. A corrected artifact or label gets a new dataset release and a change record with the previous identifier and justification.

The recipes deliberately specify analytical controls, including an equal-offset distractor and a signed flare integral with a gap. M6.0 checks their schema, hashes, joins and reference arithmetic; mapping these recipes into a scored replay and adding eligible real cases belong to later work. [Ground-truth methodology](GROUND_TRUTH.md) · [Reproduction](VALIDATION_RESULTS.md)
