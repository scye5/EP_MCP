# EP Public MCP Server — Development Roadmap

**Revision:** 0.1 (2026-11-29) | **Status:** proposed, pending upstream integration validation

## 1. Mission and scope

Build a read-only MCP service for scientific vetting of already processed Einstein Probe (EP) X-ray transient candidates. The primary deliverable is a reproducible candidate dossier, not a raw-data pipeline or an autonomous classifier. The service retrieves published candidate measurements, searches for historical counterparts, assesses stellar-flare and AGN hypotheses, and establishes historical X-ray detections and upper limits.

**In scope:** EP candidate API, GCN circulars, SIMBAD, NASA/IPAC NED, ROSAT and eROSITA source catalogues, ESA HILIGT (the service referred to as HiLGT in the requirements), supplementary Gaia stellar parameters and historical archive metadata.

**Out of scope:** downloading EP event files, rerunning EP detection or calibration, FITS reduction, operating a telescope, submitting ToO requests, and claiming definitive astrophysical classifications from positional matches alone. The EP archive and observation planning tools from the earlier architecture are deferred unless a processed-data use case establishes a need.

## 2. Architecture

```mermaid
flowchart TD
  A[EP processed candidate API] --> D[Provider adapters]
  B[GCN / SIMBAD / NED / Gaia] --> D
  C[ROSAT / eROSITA / ESA HILIGT] --> D
  E[HEASARC / mission metadata] --> D
  D --> N[Normalized records and evidence cache]
  N --> S[Scientific services: matching, history, hypothesis assessment]
  S --> M[MCP tools and resources]
  M --> U[Research agent / human reviewer]
```

Maintain independent provider adapters, typed models, deterministic scientific services, and a thin MCP transport. The agent selects tools and summarizes evidence; it must not invent missing measurements or replace calculations. Initially use SQLite for cached metadata and evidence snapshots; do not mirror large archives. Add PostgreSQL and a worker queue only if deployment load requires them.

## 3. Milestones and acceptance gates

| Milestone                   | Implementation                                                                                                                                             | Acceptance gate                                                                                                                                        |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| M0 — Contract discovery     | Obtain EP OpenAPI document, identify public candidate operations, permissions, fields, limits, localization and flux definitions; probe external providers | Save versioned API contract, redacted sample responses and provider capability matrix; mentor confirms scientific definitions                          |
| M1 — Candidate discovery    | EP adapter, candidate normalization, `list_ep_candidates`, `get_ep_candidate`, provenance and errors                                                       | Retrieve a real permitted processed candidate; preserve original fields; distinguish empty results from unavailable service                            |
| M2 — Counterpart discovery  | GCN, SIMBAD, NED, ROSAT and eROSITA adapters; uncertainty-aware matching; duplicate handling                                                               | One real candidate dossier with catalogue identifiers, separations, uncertainties and source references; synthetic wraparound and ambiguity tests pass |
| M3 — Scientific vetting     | Gaia enrichment; stellar flare energetics; AGN evidence assessment; alternative hypotheses                                                                 | Mentor-reviewed examples of plausible stellar flare, known AGN, ambiguous galaxy and missing parameters; no forced classifications                     |
| M4 — Historical constraints | HILIGT adapter, eROSITA upper-limit supplement, observation metadata fallback; band-aware flux comparison                                                  | Real detections and upper limits from documented interfaces; explicit no-coverage/unknown distinction; confidence and spectral assumptions preserved   |
| M5 — Integrated release     | `vet_ep_candidate`, MCP Inspector, structured output, documentation, remote deployment if needed                                                           | End-to-end benchmark reviewed by astronomers; reproducibility, security, partial failures and provenance tests pass                                    |

M0 is the principal external dependency; do not commit to invented EP routes. M2 and M4 can proceed in parallel using synthetic candidate fixtures. A first usable release should contain M0–M4, not wait for raw-data or real-time ingestion infrastructure.

## 4. Implementation sequence

1. Read `SCIENTIFIC_WORKFLOW.md` for the classification and comparison rules.
2. Read `IMPLEMENTATION.md` for provider contracts, schemas, tools, repository layout and test strategy.
3. Read `AGENTS.md` before using a coding agent. Keep it at the repository root when starting implementation.
4. Create an issue for each milestone and record any changed scientific assumption in a decision log.

## 5. Definition of done

A researcher can submit a candidate ID (or a sky position and uncertainty), obtain the EP measurement and event context, inspect possible counterparts, review stellar/AGN evidence, retrieve historical X-ray constraints, and reproduce the analysis from recorded parameters and references. Missing information and inconsistent provider results are visible. No unsupported claim of novelty or confirmed source identity is generated.

## 6. Verification status

The corrected EP Swagger UI and linked OpenAPI document returned HTTP 200. See [M0 contract findings](contracts/README.md). The earlier misspelled URL returned HTTP 404 to the research fetch during preparation. This does not establish that the API is unavailable to authorized users or normal browsers. Confirm candidate release permissions with the EP team. No live scientific queries, API authentication tests, or end-to-end execution were performed. External interface documentation was inspected, but provider contracts must still be pinned and tested. All tool names and internal schemas in these files are proposed interfaces, not claims about EP endpoints.

## Offline development

Use Python 3.11+ and run `uv sync --locked`, `uv run pytest`, `uv run ruff check .` and `uv run mypy` from the repository root. The default tests exercise synthetic records and mocked archive responses. See [development status](docs/DEVELOPMENT_STATUS.md) for M0 acceptance and outstanding evidence.
