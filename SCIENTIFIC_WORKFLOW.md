# Scientific vetting specification

## 1. Workflow

```mermaid
flowchart TD
 A[Processed EP candidate] --> B[Validate localization, epoch, flux, band]
 B --> C[GCN event context]
 B --> D[SIMBAD and NED cone searches]
 B --> E[ROSAT and eROSITA catalogue searches]
 C --> F[Associate and rank candidates]
 D --> F
 E --> F
 F --> G[Stellar hypothesis]
 F --> H[Galaxy / AGN hypothesis]
 F --> I[Other or ambiguous hypothesis]
 F --> J[No plausible known counterpart]
 G --> K[Historical X-ray constraints]
 H --> K
 I --> K
 J --> K
 K --> L[Evidence dossier and human review]
```

GCN, SIMBAD/NED and survey searches are baseline steps for every candidate; do not stop at the first match. HILIGT is required for unidentified candidates and useful for stellar and AGN cases when historical variability is relevant. Evaluate multiple hypotheses if the localization is crowded. Never treat no catalogue match as proof of a new astrophysical source.

## 2. Localization and association

Normalize positions to ICRS degrees, preserve epoch, error shape, confidence level, statistical/systematic components and original values. Search a region derived from the stated localization and catalogue uncertainties, not a universal fixed radius. If uncertainty is absent, require an explicitly labeled configured search radius. For stars, propagate reliable Gaia proper motions (and, where relevant, parallax/radial velocity) to the EP epoch with uncertainty propagation. For extended galaxies, preserve angular extent and nuclear position separately.

For small offsets, form the tangent-plane displacement vector $\Delta x$ and combined covariance $C = C_{\text{EP}} + C_{\text{catalogue}}$ under independent errors. Calculate $D^2=\Delta x^T C^{-1}\Delta x$. For a circular 2D Gaussian, $r_p=\sigma \sqrt{-2\ln (1-p)}$; never interpret $r_{90}$ directly as a one-dimensional sigma. Use spherical separations for general geometry and a probability map if one exists. A position likelihood density is $\exp[-D^2/2]/(2\pi \sqrt{\rm{det} C})$; dividing by local background density gives a positional likelihood ratio, not a posterior probability. Report assumptions, local density estimation and ranking ambiguity. No fabricated uncertainties or posterior probabilities.

Merge duplicates only with reliable identifiers or documented cross-identifications. A GCN statement about a possible counterpart is evidence, not a confirmed identification; retain circular number, date, excerpt or field pointer, and original qualification. Search names/aliases and relevant event time windows, and verify coordinates for candidate associations.

## 3. Stellar-flare branch

Retrieve spectral type, stellar classification, distance/parallax and quality, bolometric luminosity or photometry with justified bolometric correction and extinction, multiplicity, prior X-ray activity, and proper motion. Gaia is a supplementary source, not a prerequisite for finding stellar matches. Distinguish normal coronal stars from compact binaries, CVs and other non-coronal systems.

Use the observed EP X-ray energy flux (not optical magnitude or unconverted count rate), with a documented band and absorption convention. For an assumed stellar association at distance d:

- $L_X = 4π d² F_X$ (isotropic-equivalent X-ray luminosity).
- $L_X/L_{\text{bol}} = F_X/F_{\text{bol}}$ if both refer to consistent extinction/absorption conventions and the same object.
- $E_X = 4π d² ∫(F_X(t) − F_{\text{quiescent}}(t)) dt$ , if processed time-resolved flux and a baseline are available. A single flux times a duration is only an approximation under an explicit light-curve model; a peak flux times duration is not a measured energy.
- Enhancement $R = F_{EP}/F_{\text{quiescent}}$, or $R > F_EP/F_{UL}$ when the historical upper limit is positive and comparable (report the upper-limit confidence, not a confidence level for R unless calculated).

Propagate uncertainties, including distance and flux. Do not invert noisy or negative parallaxes blindly; use documented distance estimates or return insufficient data. For independent small fractional errors, $\sigma_L/L ≈ \sqrt{(2\sigma_d/d)² + (\sigma_F/F)²}$. For asymmetric uncertainties use sampling with a recorded seed and distribution assumptions.

Compare luminosity, duration, energy, enhancement, spectral hardness and stellar type to relevant published flare populations. The familiar coronal saturation scale $L_X/L_{\text{bol}} \sim 10^{-3}$ is a quiescent activity reference, NOT a hard flare ceiling. Extreme flares can exceed it; published ranges are band- and sample-dependent. No universal numerical rejection threshold is justified. Use reviewed, versioned reference ranges with citations and applicability bounds. Missing distance or flux should yield `insufficient_evidence`, not rejection. A plausible flare requires a credible positional association and energetics consistent with a relevant stellar population; even then it is not proof.

## 4. Galaxy / AGN branch

Retrieve NED/SIMBAD classification, literature references, redshift and quality, galaxy extent and nuclear position. Look for established Seyfert, QSO, blazar or other AGN classifications; supplement with published broad-line/BPT diagnostics, mid-IR colours, radio and X-ray evidence when available. Distinguish an established AGN host from attribution of the EP transient to that AGN.

Calculate isotropic-equivalent luminosity when redshift/distance and flux are available. For redshift $z$ and a documented power-law photon index $\Gamma$, a same-numerical-band rest-frame conversion is $L_X = 4\pi D_L^2 F_X (1+z)^{\Gamma−2}$, assuming an unbroken power law and compatible absorption conventions. Record cosmology, spectral model and band; otherwise report observed-band luminosity only or leave null. An often-used hard-band AGN indicator is L_2–10keV ≳ 10⁴² erg/s; this is neither universal nor directly applicable to EP soft-band flux without justified conversion. A galaxy without an AGN catalogue label is not evidence that it lacks an AGN. Distinguish nuclear/offset associations when resolution permits and preserve TDE, X-ray binary, supernova-related emission, and other alternatives where relevant.

Return separate `host_agn_status` (catalogued_agn, supporting_evidence, not_established, conflicting, insufficient_evidence) and `transient_agn_assessment` (supported, plausible, disfavored, insufficient_evidence). Do not use `confirmed` for a transient origin without independently verified evidence and human review.

## 5. Historical X-ray evidence

First query ROSAT (e.g. 2RXS and relevant pointed-source catalogues) and eROSITA public survey catalogues. Preserve exact catalogue release, band, epoch, quality flags, source position/error and flux uncertainties. A nearest detected source may not be the EP counterpart. For unidentified candidates, query ESA HILIGT at the EP position; if localization is large, report that a single point does not constrain the entire error region. For a plausible counterpart, query its position as well when appropriate. Additional sampled positions must be explicitly recorded and bounded by provider limits.

HILIGT may return detections or upper limits from supported missions; record its actual mission list and response semantics. Supplement with eROSITA native upper-limit service where necessary, respecting the release footprint. HEASARC or mission archive metadata can establish historical observation candidates, but a pointing alone is not a valid exposure or flux constraint. Do not derive limits from raw EP or external event data in this project.

For each historical record retain mission/instrument, observation ID or equivalent, epoch, exposure if available, query position, status, flux or limit, confidence convention, band, assumed spectral model, absorption convention, quality flags and provenance. Distinguish `detection`, `upper_limit`, `no_coverage`, `outside_release`, `unavailable`, `unknown`, and `not_queried`. A limit on an earlier epoch is not a limit on contemporaneous EP emission.

Compare EP flux to historical flux/limits only if energy bands and absorption conventions match, or if a documented spectral conversion is defensible. For photon spectrum $N(E)$, energy-band conversion is proportional to $\int E N(E) dE$ with appropriate absorption if applicable. Count-rate conversion also requires instrument response or a service-provided energy conversion factor; do not assume counts are flux. Preserve native values; report converted values separately with model dependence. Use conservative uncertainty-aware comparisons if possible. When comparison is unsupported, report `not_comparable` and why. Never substitute zero for nondetection or missing flux.

## 6. Dossier and review

Include candidate metadata; GCN context; ranked counterpart list; survey matches; historical timeline including upper limits; stellar/AGN/other hypothesis assessments; measurements and calculations; limitations; source URLs/record IDs and retrieval times. Return separate association status and physical interpretation. Suggested overall triage labels: `known_counterpart_candidate`, `multiple_plausible_counterparts`, `no_plausible_match_in_queried_sources`, `incomplete_search`. A human reviewer may revise these with an attributed decision; the service preserves evidence and revision history.

## 7. Scientific references and policy

- Pye et al. (2015), stellar X-ray flare survey: https://doi.org/10.1051/0004-6361/201526217
- Tsuboi et al. (2016), large stellar flares: https://academic.oup.com/pasj/article/68/5/90/2223523
- Hickox & Alexander (2018), AGN identification review: https://ned.ipac.caltech.edu/level5/March18/Hickox/Hickox2.html
- Example hard-band AGN selection (not a universal rule): https://doi.org/10.1088/0004-637X/764/2/176
- eROSITA upper limits methodology: https://doi.org/10.1051/0004-6361/202346773
- HILIGT overview: https://www.sciencedirect.com/science/article/pii/S2213133721000792

The equations are proposed deterministic calculations. Population thresholds and final vetting criteria require scientific review before production use.
