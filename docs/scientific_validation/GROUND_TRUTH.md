# Independent ground truth and adjudication

Ground truth is scoped to one question about one candidate, source, epoch or archive product. A catalogue identity, a source classification, and the physical cause of a transient are separate questions. A benchmark case can have independently established values on one axis and unresolved labels on another. [Reference-label schema](reference-label.schema.json)

## Reference construction for observed data

1. Define the subject, eligibility and claimed quantity first. Identify the processed EP record by the authorized snapshot and revision. Record coordinate frame, epoch and the source or observation namespace used for cross-identification.
2. Collect independent evidence. A published follow-up, a directly inspected native archive measurement or an authorized independently produced measurement may establish a scoped reference. Record the citation or archive reference, exact locator, release/version, acquisition information, and an approved artifact reference or digest where available. Record what was actually read and the supporting conditions.
3. Have an extractor document a preliminary label from the independent evidence before comparing system outputs. An independent scientific reviewer checks identity, field interpretation and applicability. Record the extractor and reviewer IDs, date, reasons and resolution. Verify that at least one reviewer is independent of extraction and implementation. If sources disagree or the applicability cannot be established, retain the disagreement and defer the assertion.
4. Freeze the reference release and its grouping before evaluating holdout cases. Append corrections as new releases, with the previous label, reason, and affected scope. Do not use a pipeline discrepancy alone as evidence to relabel a case.

The same native catalogue can test whether the adapter mapped a published field correctly when the reference is manually checked against the authoritative record. An input catalogue label or a re-run of the same query supplies no independent confirmation of transient causation. Existing MCP dossiers, provider-derived association ranks, and assessments are comparison outputs. Repeating their conclusions in a review record does not establish independence.

| Axis | Admissible reference | When to leave the answer open |
|---|---|---|
| EP field or astrometric parameter | Authoritative field definition for the exact serializer/release, or individually verified processed measurement; comparison frame and epoch stated. | Unknown units, inconsistent field revisions, unspecified error confidence or shape, incomplete motion covariance, or unverified per-measurement flux semantics. |
| Counterpart identity | Independently established association with an explicit namespace, release and identifier, or a reviewed set of admissible identities. | Positional overlap alone, conflicting identities, incomplete archive search, or unknown source resolution. |
| Stellar flare | Independent observation/analysis of a flare with a credible stellar association and relevant diagnostic evidence. Label energetic quantities separately in their measured band and time coverage. | Missing attribution, contradictory compact-system evidence or a competing origin. Consistency with a population range is supporting evidence only. |
| AGN host | Attributed spectroscopic or independently reviewed multiwavelength evidence scoped to the host. | Blank catalogue labels, insufficient data, or conflicting diagnostics. |
| AGN transient | Event-specific evidence supporting nuclear activity or establishing a competing origin. | A catalogued AGN, spatial proximity or soft X-ray luminosity without an independent event link. |
| X-ray detection or upper limit | The exact published measurement or a checked native archive request with release, record ID or position, epoch, exposure, quantity, units, band, model and confidence convention as applicable. Record source association independently if the measurement is used for an EP ratio. | A pointing alone, an unmatched cone, absent observation metadata, incompatible bands/conventions, or a limit of unknown applicability. |
| Event context and evidence adequacy | Directly inspected Circular/notice and exact revision, with explicit trigger identifier or attributed event relation, and recorded operation scope. | A keyword or date match can establish discovery context only. Truncated or unavailable archives leave the wider event scope unknown. |

## Label semantics

- A label records its case, subject and scope, reference basis, resolution state, value, and source locator. `resolved` means the reference justifies the stated value within that scope. Separate axes permit multiple statements for a case.
- An `ambiguous` counterpart label holds a set of independently admissible identities with no endorsed unique choice. It means the reviewed set is plausible, with membership assessed under the stated scope.
- `unresolved` means the evidence does not determine the property. `not_assessable` means the planned comparison cannot be made, for example because a required catalogue is unavailable. Both carry a null value and contribute to coverage reporting. They are distinct from a resolved empty identity set, which requires a declared, verified negative scope.
- `quantity` requires units and an equality or bound relation. Report an interval and its convention only when supported. Put confidence on the native quantity it belongs to, including the epoch, band, spectral model and background scope for a limit. An upper limit is a censored statement.
- An observed comparison uses `independent_reference` and a review decision. `synthetic_construction` is legal only for a declared synthetic control. The independent arithmetic checks consume the recipes and labels, with no input from the science services.

The schema provides structural requirements. Reviewer independence, truth of the cited statement, correct applicability, and authorization are review obligations. [Benchmark dataset](BENCHMARK_DATASET.md)
