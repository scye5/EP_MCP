# Data sources

| Source                                                | Role in the workflow                                                                                                      |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| Einstein Probe TDIC or authorized local export        | Processed candidate and observation metadata, identifiers, flux and localization fields, and quick-look and TA references |
| EP OpenAPI and ESA EPSA | Public coverage, product metadata and references within each service’s scope |
| AllWISE | Infrared colours and quality flags. Colours alone cannot identify an AGN |
| NADC | Query route for selected catalogues and alerts. Check route and completeness warnings |
| ATel | Astronomical reports and publication times |
| SIMBAD (CDS)                                          | Identifiers, reported object classifications, coordinates and bibliographic provenance                                    |
| NED (NASA/IPAC)                                       | Extragalactic alternatives, classification and redshift where available                                                   |
| Gaia DR3 and the associated EDR3 distance catalogue   | Astrometry, proper motion, variability and conditional distance evidence                                                  |
| ROSAT 2RXS and HEASARC ROSMASTER                      | Catalogue detections and documented pointing context                                                                      |
| eROSITA eRASS1 catalogue, eRODat and mission metadata | Catalogue detections, native point upper limits and release-specific coverage                                             |
| ESA HiLIGT                                            | Historical point flux or count-rate constraints with mission-specific assumptions                                         |
| NASA GCN                                              | Circulars and related historical context, with report, submission and event timing preserved where supported              |


Fixture mode uses clearly marked synthetic examples. Tests and benchmark replays also include separately attributed observed archive captures. A run records its own source and release. Check the relevant permissions and credits before redistributing an export, a dossier, a capture, or a linked asset.

## Measurement metadata

A policy_default identifies a convention from the versioned scientific defaults, including the adopted WXT search radius. A confirmed measurement field cites its attributed metadata or serializer. The search radius alone supplies no containment probability. [Scientific defaults](../config/scientific_defaults.yaml)
