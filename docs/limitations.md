# Limitations

- The local MCP service supports stdio. The beta scope is a dedicated process and trust domain per client. [Tested platforms and clients](release-audit.md)
- EP coordinates use equatorial J2000 and observation time uses UTC. The adopted WXT radius is 210 arcsec (3.5 arcmin). Its statistical containment remains unresolved. A separate provisionally inferred containment and WXT energy band can affect calculations where explicitly attributed.
- Dataset-specific band bounds, flux statistic, absorption convention and physical transient duration remain nullable where evidence is missing. `frac_flux` is a historical percentile, with its reference population unresolved.
- Quick looks provide visual checks only. The MCP tools expose original references and can check anonymous HTTP status. They do not obtain numerical measurements from plots, retrieve restricted science-product bodies, or derive variability significance. TA classifications can repeat catalogue evidence.
- Candidate alternatives and physical hypotheses are provisional. Coverage, sensitivity, release differences, motion and spectral assumptions can change the interpretation. A catalogue absence or pointing footprint alone cannot establish a nondetection limit or a source novelty claim.
- Replays test the software and specified cases. Quantitative population performance, localization containment, scientific calibration and broader observed acceptance require separately authorized reference samples.
