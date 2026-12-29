# positional association, v1

Call the independent async service with a normalized Observation and the three open catalogue providers. For example, inside their async context managers:

```python
from ep_mcp.services.association import SearchPolicy, associate

result = await associate(
    observation, simbad=simbad, ned=ned, gaia=gaia,
    search=SearchPolicy(frame="FK5_J2000", rationale="Native EP J2000 interpreted as FK5"),
)
```

The caller supplies its EP frame interpretation. The service transforms the center to ICRS, uses the resolved EP radius in arcseconds, and accepts an attributed radius override and additive search padding. Choose padding for the catalogue errors and motion displacement of interest. At zero padding a high-motion source outside the native cone can be missed. An override permits retrieval when EP error is missing. It never supplies the EP variance. The result includes the full observation with its unit, containment evidence and verification status, the input cone, and each archive response with its pagination state.

## Position and uncertainty

Use the EP UTC observation time as the comparison epoch, converted to TCB Julian years. NED coordinates are already transformed from FK5 J2000 by its adapter. Preserve each native row and its frame and coordinate epoch. A frame equinox alone supplies no stellar epoch. Gaia DR3 positions use J2016.0. Apply the reported proper motion in the local east and north directions with constant transverse velocity. The calculation assumes the reported motion applies to the object. Assess quality flags, binary motion, radial perspective acceleration and apparent parallax separately where relevant. A missing motion or epoch leaves the reference position labeled in the result.

For Gaia use the reported standard errors and correlations of α*, δ, μα* and μδ. With elapsed time t in Julian years the first-order position covariance is HΣHᵀ, with rows (1,0,t,0) and (0,1,0,t). Convert mas to arcseconds before forming covariance. This local approximation assumes small angular travel and negligible change of tangent basis. The optional GaiaProvider argument `aip_motion_covariance=True` requests the extra AIP columns. The extended projection has a synthetic VOTable regression test. Its live response units remain to be checked. [Gaia DR3 astrometric field definitions](https://gea.esac.esa.int/archive/documentation/GDR3/Gaia_archive/chap_datamodel/sec_dm_main_source_catalogue/ssec_dm_gaia_source.html)

For circular Gaussian containment use σ² = −r²/[2 ln(1−p)]. [Policy v5](../config/scientific_defaults.yaml) confirms 90% containment for reported WXT `pos_err`. Preserve the serializer’s unit. The adopted 210″ search radius carries no containment probability. Treat catalogue error independently. Compute the great-circle separation and bearing toward EP at the catalogue position, then form east/north displacement from that distance and bearing. For the local Gaussian model C = σ²_EP I + C_catalogue, calculate D² = ΔᵀC⁻¹Δ and f = exp(−D²/2)/(2π√det C) in inverse square arcseconds. The scope is small sky regions and point positions. Extended-object extent, nuclear offsets and probability maps require separate analysis. [Scientific workflow](../SCIENTIFIC_WORKFLOW.md#2-localization-and-association)

A row with unknown catalogue containment or incomplete propagated covariance retains a null catalogue covariance. Its `ep_only` score conditions on the reported or propagated location and omits that unresolved error term. Scores with different error knowledge warrant review together. Unusable EP containment yields an unscored row. An explicit BackgroundDensity supplies a positive surface density ρ and an account of its population and estimation. The optional dimensionless f/ρ assumes local uniformity and a background population matched to the search. The service supplies no object prior or posterior.

## Identity, ranking and completeness

Group rows by release-qualified native identity or exact catalogue designations shared by names and listed aliases. Normalize whitespace and preserve case, components and release labels. The recognized cross-catalogue namespaces are Gaia DR1–3, HD, HIP, NGC, IC, 2MASS, SDSS and WISEA. Numeric aliases stay provider-local. Unsupported designations may leave duplicates. Conflicting cross-identifications involving distinct records from one provider stay separate for review. Close positions alone never merge rows.

Each group retains all measurements and astrophysical labels. For ranking, prefer a measured position propagated to the EP epoch, then one with catalogue covariance. Order groups by descending representative log density, with unscored groups last and identifiers breaking numerical ties for display. All groups remain alternatives. A single returned candidate expresses multiplicity within the queried cones. Any unfinished archive operation yields an incomplete search even when other providers return candidates. Empty cones describe the bounded search only.
