# M3 scientific assessment

`ep_mcp.services.assessment.build_dossier` takes a positional association, optional GCN query results, a historical X-ray investigation and reviewed evidence. It returns a JSON-serializable `CandidateDossier` with policy version `ep-assessment-v1`. The dossier includes the processed EP observation, native catalogue and archive records, provider outcomes, grouped history, assessments, chronological comparisons, limitations and attributed review history. A failed provider query remains visible alongside usable results.

## Stellar flares

Use a reviewed stellar distance or the Gaia geometric distance posterior with $L_X = 4\pi d^2 F_X$. Preserve the distance method and reference. Compute distance-only, flux-only and combined endpoint ranges when source uncertainties are available. The combined endpoints describe a range of input values with no assigned joint confidence. Gaia posterior quantiles transformed at fixed flux retain their distance-only interpretation. [Gaia distance methodology](https://arxiv.org/abs/2012.05220)

An attributed, extinction-corrected bolometric flux supports $L_X/L_{\mathrm{bol}}$ for an unabsorbed EP flux in the declared band. The caller may supply published excess fluence or processed mean-flux bins and a reviewed quiescent baseline. Energy integrates signed excess over sampled intervals, including any bins below the baseline. It can be calculated with a distance and a compatible fluence when the scalar EP flux is missing. Gaps and unobserved tails remain outside the integral. EP exposure and the span of the light curve do not supply a physical flare duration.

A plausible coronal flare requires reviewed positional attribution, a stellar classification without a competing compact or AGN interpretation, and luminosity consistent with a cited population applicable to the source, band, absorption convention and flux statistic. Missing inputs or disagreement with a reference interval leave the flare assessment unresolved. Population intervals require human approval. [Scientific workflow](../SCIENTIFIC_WORKFLOW.md#3-stellar-flare-branch) · [Pye et al. stellar flare survey](https://doi.org/10.1051/0004-6361/201526217)

## AGN

The host status uses catalogue classifications and optional reviewed optical, infrared, radio, X-ray or literature diagnostics. The transient assessment uses source-specific evidence of nuclear activity or independently reviewed evidence about the event's origin. Opposing event diagnostics leave the transient unresolved. Galactic or compact-object labels conflicting with AGN host evidence remain visible. Soft-band luminosity and positional proximity alone supply no AGN classification. [AGN identification review](https://ned.ipac.caltech.edu/level5/March18/Hickox/paper.pdf)

For a positive usable redshift, the observed-band luminosity uses Astropy's Planck18 distance. An unabsorbed measurement and a reviewed EP power law covering both the observed band and the redshifted target band permit the same-numerical-band rest-frame correction $(1+z)^{\Gamma-2}$. Uncertainty endpoints apply to the observed-band luminosity. Peculiar velocities, cosmological parameter uncertainties and uncertainty in the spectral index remain outside these bounds. [Planck18 cosmology](https://docs.astropy.org/en/stable/api/astropy.cosmology.realizations.Planck18.html) · [Scientific workflow](../SCIENTIFIC_WORKFLOW.md#4-galaxy--agn-branch)

## Historical variability and ranking

Ratios require an attributed historical detection or position limit, an earlier epoch with a known time scale, usable energy-flux units, compatible bands and absorption, and a positive denominator. Flagged historical rows also require an applicability review. A detection ratio becomes a quiescent enhancement only with an attributed quiescent baseline. Upper-limit confidence stays attached to the native limit. Report the nominal lower bound and, if available and positive, a bound at the EP lower flux endpoint. Combined detection endpoint ranges use the reported EP and historical errors without assigning a joint probability. Use a power-law conversion only within the measured band under the historical investigation policy. [Scientific workflow](../SCIENTIFIC_WORKFLOW.md#5-historical-x-ray-evidence) · [Decision log](decisions.md#historical-x-ray-investigation-v1)

Rank independent support for an event origin above qualified consistency, host evidence, unresolved alternatives and reviewed evidence against an origin. Tied evidence tiers share rank. Positional alternatives retain their own ordering and search completeness. History can quantify a change in flux while the cause remains open. A singleton or an empty cone describes only the returned candidates.

## Run and review

The local discovery example uses the first source-labelled row from the maintainer's workbook and queries the configured public archives. Supply `--measurement-metadata` with a verified `MeasurementMetadata` JSON file for that row when available. This is the input for known flux absorption, statistic and measurement-specific band. The inferred WXT band stays marked until such evidence is supplied.

```sh
uv run python examples/local_candidate_discovery.py --scientific-dossier > dossier.json
uv run python examples/local_candidate_discovery.py --dossier-snapshot dossier.json \
  --assessment-evidence reviewed.json > reviewed-dossier.json
```

The second command works offline. The `AssessmentEvidence` file references the native observation digest. Historical links use the saved measurement's exact provenance, including its archive retrieval metadata. Reassessment carries forward earlier review decisions and evaluates the supplied evidence against the saved archive responses.
