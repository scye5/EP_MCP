# Changelog

Chinese version: [CHANGELOG-cn.md](CHANGELOG-cn.md).

## Unreleased

**Fixed**

- Replay and benchmark comparisons now tolerate the floating-point differences that
  `libm`, BLAS and `scipy.integrate.quad` exhibit across platforms: replay geometry
  is compared to one microarcsecond, residual diagnostics to 0.1% plus one
  microarcsecond, angle fields to 10 nanoarcseconds, and other numbers to 1e-9
  relative. Previously the suite compared frozen artefacts for exact equality and
  therefore failed on macOS arm64 while passing on Linux x86-64.
- The documented example dossier is compared with derived digests masked.
  `request_id` and `dossier_sha256` hash raw floating-point geometry, so a one-ulp
  difference between macOS and Linux changes the digest even when the numbers agree.
  Structure is still compared field by field.
- Regenerated `docs/examples/sim-001-dossier.json` from current output. The previous
  example predated the 2026-12-06 reference-frame change and the added
  `ta_records_url` field.

**Changed**

- Tool descriptions now state when to use each tool, what it requires, what it
  returns and what it must not be used for. `vet_ep_candidate` documents that it
  already runs candidate retrieval, catalogue search, GCN context, historical
  constraints and the stellar/AGN assessments, so callers no longer rebuild the
  same pipeline from atomic tools.
- Callers who supply an explicit position without a positional error are now told
  to choose a conservative radius themselves and justify it in `rationale`, instead
  of an "attributed radius" phrasing that made agents stop and ask.
- `.env.example` documents every environment variable the code reads, including
  `EP_TDIC_TOKEN_EXPIRES_AT`, `EP_ARCHIVE_MODE` and `EP_LIVE_TIMEOUT`, and the
  opt-in test switches. Spatial filtering stays command-line only and is stated as
  such.
- The bootstrap contract test now ignores comments and blank lines in
  `.env.example` instead of requiring a comment-free file.
- Candidate searches now interpret stored EP coordinates using the project
  equatorial J2000 convention (FK5 J2000 in archive transformations). Explicit
  input positions retain their supplied frame. This keeps point-query replay
  independent of the search policy frame.

**Changed** (packaging)

- Package metadata now reports `0.1.0b2`, matching the `v0.1.0b2` tag. The beta.1
  value was still in `pyproject.toml`, so `serverInfo.version` disagreed with the
  published tag.
- The long-lived branch is `release/0.1`. Naming a branch after an exact version
  meant the name went stale as soon as the version advanced.

**Added**

- A CI workflow that runs ruff, mypy and pytest on Linux and macOS with the locked
  environment. macOS is included because the floating-point regression fixed in
  this release passed on Linux and failed on macOS; a Linux-only pipeline would not
  have caught it.
- CI annotates failing case IDs on failure, because job logs of a public run
  require authentication while annotations are readable without it.
- `scripts/regenerate_sim001_example.py` and a root `conftest.py` so tests can
  import the `benchmarks` helpers.
- A stage-1 testing plan with record and defect templates under `docs/testing/`,
  so acceptance checks can be run and reported by someone other than the author.

## v0.1.0-beta.1 (proposed)

- Introduces a read-only stdio MCP service for processed Einstein Probe candidate vetting, with a credential-free synthetic example and local export mode.
- Adds catalogue, historical X-ray and GCN evidence with per-provider outcomes, alongside provisional counterpart, stellar-flare and AGN assessments.
- Adds a machine-readable EP measurement validation report covering scientific metadata, visual product references, TA review schema, cross-product consistency and optional access status.
- Isolates optional live TDIC candidate metadata from credential-free workflows.
- Binds embedded stdio instances and their result resources to one connection, checks responses for reflected TDIC credentials, and bounds archive body processing by accepting identity encoding.
- Adds researcher installation and tool guides, a non-editable installation smoke test, and a public-beta release audit.
