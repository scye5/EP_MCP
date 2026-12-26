# Demo C evaluation report

- dataset: `demo-c-evaluation-v1` (synthetic=True)
- rules version: `0.2`
- cases: 30
- label accuracy: 93.33% (nearest-neighbour baseline 80.00%, gain +13.33 pp)
- counterpart accuracy: 100.00% over 23 reliable_unique cases (P_id >= 0.9)
- insufficient recall: 100.00%
- traceability: 100.00%; provenance: 100.00%
- latency: mean 0.0020 s, max 0.0038 s

## Metrics

| metric | value | target | status | definition |
| --- | --- | --- | --- | --- |
| label_accuracy | 0.9333 | 0.8 | PASS | Exact label agreement with expert annotation (XRB-like, CV-like, excluded, insufficient). |
| counterpart_accuracy | 1.0000 | 0.9 | PASS | Among reliable_unique matches with P_id >= 0.9 and a known counterpart, fraction identifying the annotated entry. |
| insufficient_recall | 1.0000 | 0.9 | PASS | Fraction of samples annotated insufficient that receive the insufficient label. |
| traceability_rate | 1.0000 | 0.99 | PASS | Fraction of dossiers whose verdict has at least one sourced evidence record with a feature value and threshold. |
| provenance_rate | 1.0000 | 0.99 | PASS | Fraction of evidence records carrying rule_id, non-empty source and either retrieved_at or an explicit synthetic dataset provenance. |
| pipeline_success_rate | 1.0000 | 0.95 | PASS | Fraction of candidates evaluated end-to-end without an exception (fixture mode, in-process pipeline). |
| max_latency_seconds | 0.0038 | 60 | PASS | Maximum single-candidate wall time from input to dossier (fixture mode). |
| improvement_over_baseline_pp | 13.3300 | 10 | PASS | Label-accuracy gain in percentage points over the nearest-neighbour baseline without P_chance or rules. |

## Confusion (expected -> predicted)

| expected | counts |
| --- | --- |
| CV-like | CV-like: 8 |
| XRB-like | XRB-like: 8 |
| excluded-AGN | excluded-AGN: 2, insufficient: 1 |
| excluded-flare | excluded-flare: 2, insufficient: 1 |
| insufficient | insufficient: 8 |

## Robustness pairs

| group | cases | labels stable | p_chance monotonic | P_id non-increasing | score non-increasing | detail |
| --- | --- | --- | --- | --- | --- | --- |
| cv_radius | EP-DEMO-029, EP-DEMO-030 | True | True | True | True | p_chance 0.142->0.310; p_id_best 0.9698339875732874->0.9353051570810004; score 100.0->100.0; labels ['CV-like'] |
| xrb_radius | EP-DEMO-027, EP-DEMO-028 | True | True | True | True | p_chance 0.142->0.310; p_id_best 0.9576463625691249->0.9104545488624601; score 72.6->72.6; labels ['XRB-like'] |

## Per-case results

| id | category | expected | predicted | tier | score | comp | P_chance | decision | P_id | correct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EP-DEMO-001 | known_xrb | XRB-like | XRB-like | high_priority | 72.6 | 1.00 | 0.254 | reliable_unique | 0.938 | yes |
| EP-DEMO-002 | known_xrb | XRB-like | XRB-like | high_priority | 72.6 | 1.00 | 0.222 | reliable_unique | 0.957 | yes |
| EP-DEMO-003 | known_xrb | XRB-like | XRB-like | high_priority | 72.6 | 1.00 | 0.284 | reliable_unique | 0.940 | yes |
| EP-DEMO-004 | known_xrb | XRB-like | XRB-like | candidate | 67.2 | 0.84 | 0.154 | reliable_unique | 0.932 | yes |
| EP-DEMO-005 | known_xrb | XRB-like | XRB-like | candidate | 67.2 | 0.84 | 0.189 | reliable_unique | 0.932 | yes |
| EP-DEMO-006 | known_xrb | XRB-like | XRB-like | candidate | 67.2 | 0.84 | 0.269 | reliable_unique | 0.905 | yes |
| EP-DEMO-007 | known_cv | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.222 | reliable_unique | 0.952 | yes |
| EP-DEMO-008 | known_cv | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.269 | reliable_unique | 0.946 | yes |
| EP-DEMO-009 | known_cv | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.189 | reliable_unique | 0.956 | yes |
| EP-DEMO-010 | known_cv | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.154 | reliable_unique | 0.971 | yes |
| EP-DEMO-011 | known_cv | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.254 | reliable_unique | 0.953 | yes |
| EP-DEMO-012 | known_cv | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.205 | reliable_unique | 0.958 | yes |
| EP-DEMO-013 | negative_agn | excluded-AGN | insufficient | insufficient | - | - | 1.000 | p_chance_too_high | 0.126 | NO |
| EP-DEMO-014 | negative_agn | excluded-AGN | excluded-AGN | excluded | - | - | 0.136 | reliable_unique | 0.964 | yes |
| EP-DEMO-015 | negative_agn | excluded-AGN | excluded-AGN | excluded | - | - | 0.099 | reliable_unique | 0.954 | yes |
| EP-DEMO-016 | negative_flare | excluded-flare | insufficient | insufficient | - | - | 0.171 | ambiguous | 0.891 | NO |
| EP-DEMO-017 | negative_flare | excluded-flare | excluded-flare | excluded | - | - | 0.171 | reliable_unique | 0.923 | yes |
| EP-DEMO-018 | negative_flare | excluded-flare | excluded-flare | excluded | - | - | 0.171 | reliable_unique | 0.937 | yes |
| EP-DEMO-019 | negative_grb | insufficient | insufficient | insufficient | - | - | 1.000 | no_counterpart | - | yes |
| EP-DEMO-020 | negative_grb | insufficient | insufficient | insufficient | -23.1 | 0.30 | 0.099 | reliable_unique | 0.960 | yes |
| EP-DEMO-021 | boundary | insufficient | insufficient | insufficient | - | - | 1.000 | p_chance_too_high | 0.001 | yes |
| EP-DEMO-022 | boundary | insufficient | insufficient | insufficient | - | - | 1.000 | p_chance_too_high | 0.007 | yes |
| EP-DEMO-023 | boundary | insufficient | insufficient | insufficient | -25.0 | 0.55 | 0.080 | reliable_unique | 0.986 | yes |
| EP-DEMO-024 | boundary | insufficient | insufficient | insufficient | - | - | 0.061 | ambiguous | 0.492 | yes |
| EP-DEMO-025 | boundary | insufficient | insufficient | insufficient | 20.0 | 0.34 | 0.061 | reliable_unique | 0.990 | yes |
| EP-DEMO-026 | boundary | insufficient | insufficient | insufficient | - | - | 0.010 | no_counterpart | - | yes |
| EP-DEMO-027 | robustness | XRB-like | XRB-like | high_priority | 72.6 | 1.00 | 0.142 | reliable_unique | 0.958 | yes |
| EP-DEMO-028 | robustness | XRB-like | XRB-like | high_priority | 72.6 | 1.00 | 0.310 | reliable_unique | 0.910 | yes |
| EP-DEMO-029 | robustness | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.142 | reliable_unique | 0.970 | yes |
| EP-DEMO-030 | robustness | CV-like | CV-like | high_priority | 100.0 | 0.77 | 0.310 | reliable_unique | 0.935 | yes |

## Notes

- Dataset is a synthetic 30-case replay; metrics validate the pipeline logic, not real-sky performance.
- Counterpart accuracy only covers cases where the pipeline itself reports a reliable unique match with P_id >= 0.9.
- In fixture mode there are no external tool calls; pipeline_success_rate measures deterministic in-process execution.
- Robustness checks compare the 12 arcsec and 40 arcsec localization of the same source within each pair.
