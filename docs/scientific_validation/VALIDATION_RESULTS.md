# M6.0 validation results

Run recorded on 2026-12-03 against the M5.3 implementation at `f5df7926f1d406133d1f9698c1b94a40f9753594` with the M6.0 documentation, benchmark artifacts, and contract tests in this change. The environment used uv 0.13.12, Python 3.12.16 and pytest 9.2.0 from the repository lockfile.

## Framework and software checks

| Check | Observed result |
|---|---|
| Benchmark integrity | The manifest and reference-label bundle validated against Draft 2020-12. The test checked SHA-256 pins, unique identities, dataset/version consistency, label-to-case joins and the synthetic recipe locators for 11 synthetic cases and 27 labels. |
| Synthetic reference arithmetic | The suite independently recomputed angular conversion, flux preservation, Gaia displacement and variance, signed mean-bin fluence across a gap, a neutral AGN K-correction, and historical conversion and ratio bounds. It checked the native limit's confidence scope and the absence of a ratio confidence claim. The calculations read only constructed recipes and labels. |
| Existing software regression | The baseline suite passed 285 tests with 28 opt-in tests skipped. With M6.0 it passed 288 tests with 28 skipped, including the fixture MCP stdio subprocess. The default suite uses fixtures or mocks for archive inputs. |
| Static checks | `uv run ruff check .` passed. `uv run mypy --strict` passed on 47 source files. `git diff --check` passed. |

`tests/science/` covers the software's analytical and regression behavior. The M6.0 tests in `tests/contract/test_scientific_validation.py` check benchmark integrity and arithmetic independently of the implementation. Agreement between pipeline outputs and independent astronomical labels is a separate scientific evaluation. [Benchmark dataset](BENCHMARK_DATASET.md) · [Evaluation definitions](METRIC_DEFINITIONS.md)

## Reproduce the recorded checks

Run from the repository root with the M6.0 files and its lockfile. The full suite starts real stdio subprocesses. In the development environment it ran outside the workspace sandbox to allow the MCP SDK's event-loop wakeups. Live opt-in flags were unset for this run.

```sh
uv run pytest -q tests/contract/test_scientific_validation.py
uv run pytest
uv run ruff check .
uv run mypy --strict
git diff --check
sha256sum uv.lock docs/scientific_validation/benchmark-manifest.json \
  docs/scientific_validation/synthetic-recipes.json \
  docs/scientific_validation/synthetic-reference-labels.json
```

| Artifact | SHA-256 |
|---|---|
| `uv.lock` | `b4542db19333a8327e1dec66965717ba72abbaea602307abace500aa0104d254` |
| `benchmark-manifest.json` | `08d8bbacc4c993143352e73c2e9609a2de69e3df28d44d264d963e96de100f3e` |
| `synthetic-recipes.json` | `07deb19b5efdefa180c326887c99b9b63e33fc426cf2097a00014b15d988dd42` |
| `synthetic-reference-labels.json` | `138f81bd2874b036e98816c0e91873f7d763b93ff3d54c759df4693bca59e04b` |

## Scientific evaluation status

Every observed-data denominator is zero in this release. No independent astronomical cohort was admitted or scored. The seed recipes have no service-output replay in M6.0. Retrieval and ranking accuracy, localization calibration, archival sensitivity, derived-quantity accuracy, and stellar or AGN case performance remain unmeasured. The 28 skipped checks are opt-in software integrations. Prior public-archive probes document provider behavior and can supply leads for independent review. [Archive verification](../DEVELOPMENT_STATUS.md) · [Reference rules](GROUND_TRUTH.md)

Dependencies for later scientific evaluation are authorized processed EP snapshots and case-level metadata, native archive evidence with release and observation scope, independent event or host attribution, and an astronomer-reviewed frozen reference cohort with approved scoring gates. In particular, EP flux statistic and absorption, native positional-error confidence and shape, measurement-specific energy bands, and WXT processed light-curve availability remain open. [Uncertainty register](SCIENTIFIC_UNCERTAINTIES.md)

## M6.1 EP science product validation

On 2026-12-03 UTC, the WXT export replay matched **99/99** candidate IDs. All matched rows agree on RA, Dec, `pos_err`, flux, observation time, exposure, Source ID, observation, detector, source index and selection version. In the 1,236-row full export, the converted native `pos_err` range was **108.36–213.54 arcsec**, with one reported value above the confirmed 210 arcsec adopted radius. There were **zero** groups with two processing revisions. These comparisons measure record agreement and field ranges. Measurement accuracy and coverage of the adopted radius require independent evidence.

The three WXT quick-look GIFs matched prior checksums. The rendered image labels an exposure of 2,445 s, the light curve labels a nominal 6.036 s bin and counts per second, and the spectrum labels normalized counts per second per keV. Anonymous image, light-curve and spectrum inventories each returned 404. Review history returned 403 and SO detail returned a 302 redirect. The observed denominator for a matched WCS centroid, numerical light curve, fitted spectrum and cross-revision product comparison remains zero. The local replay command, probe method, file hashes, uncertainties, and the remaining experiment requirements are in the [measurement report](EP_MEASUREMENT_VALIDATION.md).

Software checks for this workspace revision produced **323 passed and 30 opt-in cases skipped** from `uv run pytest`. `uv run ruff check .` and `uv run mypy --strict` passed. The full suite used local stdio subprocesses outside the workspace sandbox. The software results are separate from the WXT evidence.

The M6.1.5 software report consolidates those evidence types for a candidate snapshot with a canonical JSON digest. Credential-free fixture execution and mocked authenticated execution verify the report and resource handling. The earlier observed WXT numerical validation denominator remains zero. [Unified report](M6.1_VALIDATION_REPORT.md)
