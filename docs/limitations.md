# Limitations

- HTTPS access depends on session permissions. Local stdio uses a dedicated process. Detailed results belong to the session that created them.
- EP coordinates use equatorial J2000 and observation time uses UTC. WXT uses a 210 arcsec search radius without a containment probability. The reported WXT positional error has 90% containment. Its unit depends on the serializer. The default WXT energy band remains inferred.
- Dataset-specific band bounds, flux statistic, absorption convention and physical transient duration remain nullable where evidence is missing. `frac_flux` is a historical percentile, with its reference population unresolved.
- Quick looks provide visual checks only. The MCP tools expose original references and can check anonymous HTTP status. Authorized sessions can read numerical level-3 light curves and spectra with `get_ep_products` (`action="processed"`). No measurements are inferred from plots. A file may cover multiple sources. TA classifications can repeat catalogue evidence.
- Candidate alternatives and physical hypotheses are provisional. Coverage, sensitivity, release differences, motion and spectral assumptions can change the interpretation. A catalogue absence or pointing footprint alone cannot establish a nondetection limit or a source novelty claim.
- Replays test the software and specified cases. Quantitative population performance, localization containment, scientific calibration and broader observed acceptance require separately authorized reference samples.
