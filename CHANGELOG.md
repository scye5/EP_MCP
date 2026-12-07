# Changelog

## Unreleased

- Replay and benchmark comparisons now tolerate the floating-point differences that
  `libm`, BLAS and `scipy.integrate.quad` exhibit across platforms: replay geometry
  is compared to one microarcsecond, residual diagnostics to 0.1% plus one
  microarcsecond, angle fields to 10 nanoarcseconds, and other numbers to 1e-9
  relative. Previously the suite compared frozen artefacts for exact equality and
  therefore failed on macOS arm64 while passing on Linux x86-64.
- Regenerated `docs/examples/sim-001-dossier.json` from current output. The previous
  example predated the 2026-12-06 reference-frame change and the added
  `ta_records_url` field.
- Added `scripts/regenerate_sim001_example.py` and a root `conftest.py` so tests can
  import the `benchmarks` helpers.

- Candidate searches now interpret stored EP coordinates using the project equatorial J2000 convention (FK5 J2000 in archive transformations). Explicit input positions retain their supplied frame. This keeps point-query replay independent of the search policy frame.

## v0.1.0-beta.1 (proposed)

- Introduces a read-only stdio MCP service for processed Einstein Probe candidate vetting, with a credential-free synthetic example and local export mode.
- Adds catalogue, historical X-ray and GCN evidence with per-provider outcomes, alongside provisional counterpart, stellar-flare and AGN assessments.
- Adds a machine-readable EP measurement validation report covering scientific metadata, visual product references, TA review schema, cross-product consistency and optional access status.
- Isolates optional live TDIC candidate metadata from credential-free workflows.
- Binds embedded stdio instances and their result resources to one connection, checks responses for reflected TDIC credentials, and bounds archive body processing by accepting identity encoding.
- Adds researcher installation and tool guides, a non-editable installation smoke test, and a public-beta release audit.
