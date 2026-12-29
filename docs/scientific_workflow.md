# Scientific workflow

[Policy v5](../config/scientific_defaults.yaml) confirms 90% containment for reported WXT `pos_err`. The default 210″ search radius has no containment probability. The 0.1–6.0 keV band is inferred when measurement-specific metadata is missing.

1. Retrieve a processed EP detection or provide a normalized observation. Confirm the observation and detector, time in UTC, equatorial J2000 coordinates, and processing revision. Inspect the measured, adopted and inferred localization quantities separately.
2. Run `validate_ep_measurements`. Read its resource to review per-field provenance, null measurements, identifier and revision consistency, and product availability. Use accessible quick-look images for visual localization, curves for qualitative timing and spectra for qualitative shape. Preserve the original links and their access status.
3. Run `vet_ep_candidate`. Inspect all plausible positional alternatives and the uncertainty and motion terms applied. Catalogue evidence and TA labels may share provenance. Review correlated evidence together when judging classifications.
4. Inspect historical detections, survey or pointing coverage, and point sensitivity. Compare flux or limits only under recorded band, absorption and statistic assumptions. Keep constraints at the EP centre and at a chosen counterpart separate. Review GCN context and follow-up evidence by position, time and source report.
5. Review the stellar-flare and AGN assessments and their assumptions. A result is conditional on the chosen counterpart, localization, epoch and available measurements. Keep alternatives and `insufficient_information` in the record where the evidence requires them. Save the dossier, digest, modes and configuration when permitted by the data owner.
