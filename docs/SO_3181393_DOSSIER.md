# WXT candidate SO 3181393

**Counterpart unresolved.** The M2.9 rerun retrieved 35 SIMBAD, 173 NED and 133 Gaia DR3 records inside the candidate cone. Each query completed within its configured budget. Entries across catalogues can describe the same object. The five-row samples and their provenance below are retained from the original investigation.

## M2.9 query results on 2026-12-02 UTC

| Provider and endpoint | Normalized records | Complete | Truncated | Scope or warning |
|---|---:|---|---|---|
| [Harvard SIMBAD](https://simbad.cfa.harvard.edu/simbad/sim-tap/sync) | 35 | Yes | No | Single-page verification after an ordered request timed out. Budget 100. |
| [NED DBR](https://ned.ipac.caltech.edu/NED::API/ConeSearchByPosition) | 173 | Yes | No | 173 available, budget 250. |
| [AIP Gaia DR3](https://gaia.aip.de/tap/sync) | 133 | Yes | No | Two pages, budget 500. No geometric-distance join. |
| [GCN Circulars](https://gcn.nasa.gov/circulars) | 5 | Yes | No after traversal | All three index pages read. Five of 15 submissions passed the UTC filter. Follow-up searches returned two and one. |
| [Fermi](https://gcn.gsfc.nasa.gov/fermi_grbs.html), [Swift](https://gcn.gsfc.nasa.gov/swift_grbs.html), [INTEGRAL](https://gcn.gsfc.nasa.gov/integral_grbs.html) | 16, 0, 0 | No | Yes | Each Classic index reached 65,536 bytes. |
| [GCN Viewer](https://heasarc.gsfc.nasa.gov/wsgi-scripts/tach/gcn_v2/tach.wsgi/graphql) | 0 | Yes | No | Zero matching indexed rows. |
| [ESA HiLIGT](https://xmmuls.esac.esa.int/ULSnewservice_passthru) | 2 ROSAT, 6 eROSITA | Yes | No | Normalized measurement quantities. |
| [VizieR](https://vizier.cfa.harvard.edu/viz-bin/votable) | 0 ROSAT, 0 eROSITA | Yes | No | Both catalogue cones empty, sensitivity unknown. |
| [eRODat native limits](https://erosita.mpe.mpg.de/erodat/upperlimit/service) | 2 | Yes | No | Two background conventions at the requested position. |

Catalogue response digests for the M2.9 verification, in retrieval order within each query:

- SIMBAD — 2026-12-02T06:43:23.413188Z `d37b93b215e6d7515c40d9f38ad3a71672a0c421cae5346b40c2e8ccbb47d337`
- NED — 2026-12-02T06:42:25.142854Z `199ff6e93e8bf6822c044e45fe6d31e2995d82afc7054362c458710fdcb10278`
- Gaia — 2026-12-02T06:42:29.492718Z `4b195429809a766450032ba62ffe695d42ab7dfc8f2566c9c91bafc4806fb3fd`, 2026-12-02T06:42:49.719303Z `3d7c81092a118acf405a3dd30ba23e908365f67fd12010ae5a993f675a6ea490`

## EP measurement

The local shortcut workbook, Sheet1 row 2, records 2026-11-18 09:10:43 UTC at J2000 (77.663°, +16.517°). The cone used FK5 J2000 and a 169.14 arcsec radius. The WXT native arcminute unit, 90% containment and 0.5–4 keV band are inferred defaults. The recorded flux is 2.66 × 10⁻¹¹ erg cm⁻² s⁻¹. Its statistic and absorption convention are unresolved. The workbook SHA-256 is `19cef1972120a068c9c32ba25b4d39da79ed1d6e74c6a44ebcfb891652a0fee0`.

## Catalogue entries from the original five-row samples

Separations are great-circle distances from the WXT center. Rows are sorted by separation within each returned sample. SIMBAD coordinate-error axes use mas and angle in degrees, with unspecified containment. Gaia lists its reference-epoch (J2016.0 TCB) RA and Dec errors in mas and their dimensionless correlation. Gaia separations use that epoch. The NED cone did not return per-object coordinate errors. No joint positional likelihood was calculated.

| Catalogue | Identifier | Separation (arcsec) | Reported positional uncertainty |
|---|---|---:|---|
| SIMBAD | [HD 241289](https://simbad.cds.unistra.fr/simbad/sim-id?Ident=HD%20241289) | 42.08 | 0.017 × 0.0105 mas, 90° |
| SIMBAD | [PM2000 221574](https://simbad.cds.unistra.fr/simbad/sim-id?Ident=PM2000%20221574) | 54.76 | 0.0406 × 0.0264 mas, 90° |
| SIMBAD | [PM2000 221699](https://simbad.cds.unistra.fr/simbad/sim-id?Ident=PM2000%20221699) | 65.03 | 0.0414 × 0.0265 mas, 90° |
| SIMBAD | [NGC  1807](https://simbad.cds.unistra.fr/simbad/sim-id?Ident=NGC%20%201807) | 139.25 | Unavailable in cone response |
| SIMBAD | [PM2000 221525](https://simbad.cds.unistra.fr/simbad/sim-id?Ident=PM2000%20221525) | 142.08 | 60 × 60 mas, 90° |
| NED | [WISEA J051038.68+163103.4](https://ned.ipac.caltech.edu/byname?objname=WISEA%20J051038.68%2B163103.4) | 6.65 | Unavailable in cone response |
| NED | [WISEA J051037.62+163056.5](https://ned.ipac.caltech.edu/byname?objname=WISEA%20J051037.62%2B163056.5) | 21.76 | Unavailable in cone response |
| NED | [WISEA J051040.35+163116.5](https://ned.ipac.caltech.edu/byname?objname=WISEA%20J051040.35%2B163116.5) | 23.51 | Unavailable in cone response |
| NED | [2MASS J05103912+1630331](https://ned.ipac.caltech.edu/byname?objname=2MASS%20J05103912%2B1630331) | 26.51 | Unavailable in cone response |
| NED | [WISEA J051037.41+163114.4](https://ned.ipac.caltech.edu/byname?objname=WISEA%20J051037.41%2B163114.4) | 27.82 | Unavailable in cone response |
| Gaia | [Gaia DR3 3394657561378001152](https://gaia.aip.de/tap/sync?REQUEST=doQuery&LANG=ADQL&FORMAT=votable&MAXREC=6&QUERY=SELECT+TOP+6+g.source_id%2C+g.ref_epoch%2C+g.ra%2C+g.dec%2C+g.parallax%2C+g.parallax_error%2C+g.pmra%2C+g.pmdec%2C+g.phot_g_mean_mag%2C+g.bp_rp%2C+g.ruwe%2C+g.classprob_dsc_combmod_star%2C+g.classprob_dsc_combmod_galaxy%2C+g.classprob_dsc_combmod_quasar%2C+a.best_class_name%2C+g.ra_error%2C+g.dec_error%2C+g.ra_dec_corr+FROM+gaiadr3.gaia_source+AS+g+LEFT+OUTER+JOIN+gaiadr3.vari_classifier_result+AS+a+ON+a.source_id%3Dg.source_id+WHERE+1%3DCONTAINS%28POINT%28%27ICRS%27%2Cg.ra%2Cg.dec%29%2CCIRCLE%28%27ICRS%27%2C77.66299255638948%2C16.51700486004094%2C0.04698333333333333%29%29) | 112.99 | σRA 0.4801, σDec 0.3378, ρ -0.0585 |
| Gaia | [Gaia DR3 3394657527019221632](https://gaia.aip.de/tap/sync?REQUEST=doQuery&LANG=ADQL&FORMAT=votable&MAXREC=6&QUERY=SELECT+TOP+6+g.source_id%2C+g.ref_epoch%2C+g.ra%2C+g.dec%2C+g.parallax%2C+g.parallax_error%2C+g.pmra%2C+g.pmdec%2C+g.phot_g_mean_mag%2C+g.bp_rp%2C+g.ruwe%2C+g.classprob_dsc_combmod_star%2C+g.classprob_dsc_combmod_galaxy%2C+g.classprob_dsc_combmod_quasar%2C+a.best_class_name%2C+g.ra_error%2C+g.dec_error%2C+g.ra_dec_corr+FROM+gaiadr3.gaia_source+AS+g+LEFT+OUTER+JOIN+gaiadr3.vari_classifier_result+AS+a+ON+a.source_id%3Dg.source_id+WHERE+1%3DCONTAINS%28POINT%28%27ICRS%27%2Cg.ra%2Cg.dec%29%2CCIRCLE%28%27ICRS%27%2C77.66299255638948%2C16.51700486004094%2C0.04698333333333333%29%29) | 115.88 | σRA 0.6458, σDec 0.4927, ρ -0.1071 |
| Gaia | [Gaia DR3 3394657625803001344](https://gaia.aip.de/tap/sync?REQUEST=doQuery&LANG=ADQL&FORMAT=votable&MAXREC=6&QUERY=SELECT+TOP+6+g.source_id%2C+g.ref_epoch%2C+g.ra%2C+g.dec%2C+g.parallax%2C+g.parallax_error%2C+g.pmra%2C+g.pmdec%2C+g.phot_g_mean_mag%2C+g.bp_rp%2C+g.ruwe%2C+g.classprob_dsc_combmod_star%2C+g.classprob_dsc_combmod_galaxy%2C+g.classprob_dsc_combmod_quasar%2C+a.best_class_name%2C+g.ra_error%2C+g.dec_error%2C+g.ra_dec_corr+FROM+gaiadr3.gaia_source+AS+g+LEFT+OUTER+JOIN+gaiadr3.vari_classifier_result+AS+a+ON+a.source_id%3Dg.source_id+WHERE+1%3DCONTAINS%28POINT%28%27ICRS%27%2Cg.ra%2Cg.dec%29%2CCIRCLE%28%27ICRS%27%2C77.66299255638948%2C16.51700486004094%2C0.04698333333333333%29%29) | 131.48 | σRA 0.06978, σDec 0.04477, ρ -0.01565 |
| Gaia | [Gaia DR3 3394657625803005952](https://gaia.aip.de/tap/sync?REQUEST=doQuery&LANG=ADQL&FORMAT=votable&MAXREC=6&QUERY=SELECT+TOP+6+g.source_id%2C+g.ref_epoch%2C+g.ra%2C+g.dec%2C+g.parallax%2C+g.parallax_error%2C+g.pmra%2C+g.pmdec%2C+g.phot_g_mean_mag%2C+g.bp_rp%2C+g.ruwe%2C+g.classprob_dsc_combmod_star%2C+g.classprob_dsc_combmod_galaxy%2C+g.classprob_dsc_combmod_quasar%2C+a.best_class_name%2C+g.ra_error%2C+g.dec_error%2C+g.ra_dec_corr+FROM+gaiadr3.gaia_source+AS+g+LEFT+OUTER+JOIN+gaiadr3.vari_classifier_result+AS+a+ON+a.source_id%3Dg.source_id+WHERE+1%3DCONTAINS%28POINT%28%27ICRS%27%2Cg.ra%2Cg.dec%29%2CCIRCLE%28%27ICRS%27%2C77.66299255638948%2C16.51700486004094%2C0.04698333333333333%29%29) | 141.67 | σRA 0.06346, σDec 0.04098, ρ -0.02859 |
| Gaia | [Gaia DR3 3394657591443267712](https://gaia.aip.de/tap/sync?REQUEST=doQuery&LANG=ADQL&FORMAT=votable&MAXREC=6&QUERY=SELECT+TOP+6+g.source_id%2C+g.ref_epoch%2C+g.ra%2C+g.dec%2C+g.parallax%2C+g.parallax_error%2C+g.pmra%2C+g.pmdec%2C+g.phot_g_mean_mag%2C+g.bp_rp%2C+g.ruwe%2C+g.classprob_dsc_combmod_star%2C+g.classprob_dsc_combmod_galaxy%2C+g.classprob_dsc_combmod_quasar%2C+a.best_class_name%2C+g.ra_error%2C+g.dec_error%2C+g.ra_dec_corr+FROM+gaiadr3.gaia_source+AS+g+LEFT+OUTER+JOIN+gaiadr3.vari_classifier_result+AS+a+ON+a.source_id%3Dg.source_id+WHERE+1%3DCONTAINS%28POINT%28%27ICRS%27%2Cg.ra%2Cg.dec%29%2CCIRCLE%28%27ICRS%27%2C77.66299255638948%2C16.51700486004094%2C0.04698333333333333%29%29) | 149.16 | σRA 0.8645, σDec 0.6424, ρ -0.08668 |

## Trigger-time and follow-up evidence

The trigger search covered ±12 hours around the WXT observation. The direct Fermi Classic search returned 16 notice blocks for four triggers. Two triggers had explicit report associations. Neither the Swift nor INTEGRAL prefix returned an in-window notice. All three Classic indices hit their 65,536-byte limit. The historical Viewer returned zero rows for this window. No modern EP/WXT notice capture was supplied. Coverage remains unknown beyond the queried sources.

| Fermi trigger | Circulars | Positional evidence |
|---|---|---|
| 816700674 | [46317](https://gcn.nasa.gov/circulars/46317), [46321](https://gcn.nasa.gov/circulars/46321) | The original center was 80.45° away with a 7.7° statistical uncertainty. The correction gives (340.4°, −6.4°), 98.75° away, with an 8.6° statistical uncertainty. |
| 816659441 | [46319](https://gcn.nasa.gov/circulars/46319) | Center separation 101.90°, reported statistical uncertainty 14.7°. |
| 816654613 and 816645341 | No explicit trigger match in the retrieved Circulars | Each notice revision remains independently addressable in the JSON output. |

The original circular discovery read two five-row pages in the 24 hours after observation. Five submissions passed the exact timestamp filter. A third page remained. Separate exact-phrase searches without date limits retrieved the correction and retained reports with the same archive event identifier. The reported scalar GBM errors omit the localization systematics included in their probability maps. No map probability was integrated. The earlier FXT report gave a center 63.25° away and an approximately 10″ radius at 90% confidence. [FXT report](https://gcn.nasa.gov/circulars/46316)

## Historical X-ray context

At the candidate direction, ESA HiLIGT returned a ROSAT survey detection of 0.6618 ± 0.0395 ct/s and a model-dependent 0.2–2.0 keV flux of (7.14 ± 0.43) × 10⁻¹² erg cm⁻² s⁻¹. Its eROSITA 0.2–2.0 keV upper limit was 1.65 × 10⁻¹³ erg cm⁻² s⁻¹ at a reported 3σ. These conversions use a power law of slope 1.7 and NH = 3 × 10²⁰ cm⁻². Historical source identity remains unresolved.

The native eROSITA DR1 positional service flagged proximity to a detected source. It reported one-sided 3σ limits in 0.2–2.3 keV of 1.83 × 10⁻¹³ erg cm⁻² s⁻¹ for smooth background and 1.55 × 10⁻¹³ for a hypothetical additional source using the source-map background. The native conversion used photon index 2. The ROSAT and eROSITA catalogue queries returned no entries under their own query parameters. The JSON preserves those outcomes and groups overlapping products. The differences in energy band, spectral model and source attribution preclude a direct WXT brightening factor.

## Reproduction and provenance

Run `uv run python examples/local_candidate_discovery.py` from the repository root. The JSON includes the local row and input file digest, request parameters, per-provider outcomes, native row fields, retrieval timestamps, report URLs and response digests. To include a real, authorized EP/WXT v7.3.0 JSONL capture, pass `--wxt-capture PATH`. Live catalogues and capped result sets may change.

| Catalogue response | Retrieved UTC | SHA-256 |
|---|---|---|
| SIMBAD | 2026-12-02T05:59:08.069366Z | `40abfc516bb5a352fe411812ca6e9c154b7ec88c1741313238c8626adcf4e883` |
| NED | 2026-12-02T05:59:10.693048Z | `7294727a18d78ff35deedee43d3f892a3b7ebee059e7f7be1cad2ebe9a8c5be8` |
| Gaia | 2026-12-02T05:59:51.324441Z | `52ada25ee868a4083c9cd42d1a272ad5d7a7d37d0dabc7b99a6905c33bfbb50a` |
