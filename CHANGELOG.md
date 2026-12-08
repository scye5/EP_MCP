# Changelog

Chinese version: [CHANGELOG-cn.md](CHANGELOG-cn.md).

Each entry ends with its date, the Git author, and the commit that introduced it,
in the form `(YYYY-MM-DD · author · commit)`.

## Unreleased

## Unreleased

**Fixed**

- When a reply exceeds the 24 KB inline limit, the status is now `partial` and the
  warning carries the result URI. The data was always reachable through the
  resource, but the status stayed `ok` with a `null` result, so a caller reading
  only `result.items` concluded that nothing matched. (2026-12-08 · dengxiangwen · pending)
- `list_ep_candidates` now defaults to five rows per page instead of ten, and its
  description states that larger pages can exceed the inline limit. Live windows
  can hold thousands of candidates, so a 50-row page always degraded to a
  resource. (2026-12-08 · dengxiangwen · pending)

- Hash-derived identifiers are now computed from coordinates rounded to 12
  significant digits. `request_id` and `dossier_sha256` used to hash raw
  floating-point geometry, so the same query produced different digests on
  macOS and Linux even when the numbers agreed to 15 digits. Twelve digits
  remove that noise while staying far finer than any EP quantity.
  (2026-12-08 · dengxiangwen · pending)

## v0.1.0-beta.2 (2026-12-08)

**Fixed**

- Replay and benchmark comparisons now tolerate the floating-point differences that
  `libm`, BLAS and `scipy.integrate.quad` exhibit across platforms: replay geometry
  is compared to one microarcsecond, residual diagnostics to 0.1% plus one
  microarcsecond, angle fields to 10 nanoarcseconds, and other numbers to 1e-9
  relative. Previously the suite compared frozen artefacts for exact equality and
  therefore failed on macOS arm64 while passing on Linux x86-64.
  (2026-12-07 · dengxiangwen · 37448da)
- The documented example dossier is compared with derived digests masked.
  `request_id` and `dossier_sha256` hash raw floating-point geometry, so a one-ulp
  difference between macOS and Linux changes the digest even when the numbers agree.
  Structure is still compared field by field.
  (2026-12-07 · dengxiangwen · 68e6e26)
- Regenerated `docs/examples/sim-001-dossier.json` from current output. The previous
  example predated the 2026-12-06 reference-frame change and the added
  `ta_records_url` field.
  (2026-12-07 · dengxiangwen · 37448da)

**Changed**

- Tool descriptions now state when to use each tool, what it requires, what it
  returns and what it must not be used for. `vet_ep_candidate` documents that it
  already runs candidate retrieval, catalogue search, GCN context, historical
  constraints and the stellar/AGN assessments, so callers no longer rebuild the
  same pipeline from atomic tools.
  (2026-12-07 · dengxiangwen · f9f7d71)
- Callers who supply an explicit position without a positional error are now told
  to choose a conservative radius themselves and justify it in `rationale`, instead
  of an "attributed radius" phrasing that made agents stop and ask.
  (2026-12-07 · dengxiangwen · 4a5d915)
- `.env.example` documents every environment variable the code reads, including
  `EP_TDIC_TOKEN_EXPIRES_AT`, `EP_ARCHIVE_MODE` and `EP_LIVE_TIMEOUT`, and the
  opt-in test switches. Spatial filtering stays command-line only and is stated as
  such.
  (2026-12-07 · dengxiangwen · f9f7d71)
- The bootstrap contract test now ignores comments and blank lines in
  `.env.example` instead of requiring a comment-free file.
  (2026-12-07 · dengxiangwen · f9f7d71)
- Package metadata now reports `0.1.0b2`, matching the `v0.1.0b2` tag. The beta.1
  value was still in `pyproject.toml`, so `serverInfo.version` disagreed with the
  published tag.
  (2026-12-08 · dengxiangwen · 16bb9b8)
- The long-lived branch is `release/0.1`. Naming a branch after an exact version
  meant the name went stale as soon as the version advanced.
  (2026-12-08 · dengxiangwen · 16bb9b8)

**Added**

- A CI workflow that runs ruff, mypy and pytest on Linux and macOS with the locked
  environment. macOS is included because the floating-point regression fixed in
  this release passed on Linux and failed on macOS; a Linux-only pipeline would not
  have caught it.
  (2026-12-07 · dengxiangwen · 8ad0eae)
- CI annotates failing case IDs on failure, because job logs of a public run
  require authentication while annotations are readable without it.
  (2026-12-07 · dengxiangwen · 22c07fe)
- `scripts/regenerate_sim001_example.py` and a root `conftest.py` so tests can
  import the `benchmarks` helpers.
  (2026-12-07 · dengxiangwen · 37448da)
- A stage-1 testing plan with record and defect templates under `docs/testing/`,
  so acceptance checks can be run and reported by someone other than the author.
  (2026-12-07 · dengxiangwen · 307dbf2)

## v0.1.0-beta.1 (2026-12-06)

- Introduces a read-only stdio MCP service for processed Einstein Probe candidate
  vetting, with a credential-free synthetic example and local export mode.
  (2026-12-06 · scye5 · 2e7091b)
- Adds catalogue, historical X-ray and GCN evidence with per-provider outcomes,
  alongside provisional counterpart, stellar-flare and AGN assessments.
  (2026-12-06 · scye5 · 2e7091b)
- Adds a machine-readable EP measurement validation report covering scientific
  metadata, visual product references, TA review schema, cross-product consistency
  and optional access status.
  (2026-12-06 · scye5 · 2e7091b)
- Isolates optional live TDIC candidate metadata from credential-free workflows.
  (2026-12-06 · scye5 · 2e7091b)
- Binds embedded stdio instances and their result resources to one connection,
  checks responses for reflected TDIC credentials, and bounds archive body
  processing by accepting identity encoding.
  (2026-12-06 · scye5 · 2e7091b)
- Adds researcher installation and tool guides, a non-editable installation smoke
  test, and a public-beta release audit.
  (2026-12-06 · scye5 · 2e7091b)
- Candidate searches now interpret stored EP coordinates using the project
  equatorial J2000 convention (FK5 J2000 in archive transformations). Explicit
  input positions retain their supplied frame. This keeps point-query replay
  independent of the search policy frame.
  (2026-12-06 · scye5 · 0bb02e6)
