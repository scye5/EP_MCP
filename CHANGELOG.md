# Changelog

## v0.1.0-beta.2

- Adds Docker deployment over authenticated Streamable HTTP, with read-only mounts for real EP candidate exports and retained local stdio support.
- Adds NADC catalogue routes and bounded eROSITA DR1 fallback through VizieR and NADC. Retains provider-specific errors and incomplete results.
- Adds HiLIGT XMM-slew history with reported energy bands, upper-limit significance, spectral models and provenance in the scientific summary.
- Adds real WXT remote acceptance and opt-in EP260927a archive and MCP regression checks.

- Candidate searches now interpret stored EP coordinates using the project equatorial J2000 convention (FK5 J2000 in archive transformations). Explicit input positions retain their supplied frame. This keeps point-query replay independent of the search policy frame.

## v0.1.0-beta.1 (proposed)

- Introduces a read-only stdio MCP service for processed Einstein Probe candidate vetting, with a credential-free synthetic example and local export mode.
- Adds catalogue, historical X-ray and GCN evidence with per-provider outcomes, alongside provisional counterpart, stellar-flare and AGN assessments.
- Adds a machine-readable EP measurement validation report covering scientific metadata, visual product references, TA review schema, cross-product consistency and optional access status.
- Isolates optional live TDIC candidate metadata from credential-free workflows.
- Binds embedded stdio instances and their result resources to one connection, checks responses for reflected TDIC credentials, and bounds archive body processing by accepting identity encoding.
- Adds researcher installation and tool guides, a non-editable installation smoke test, and a public-beta release audit.
