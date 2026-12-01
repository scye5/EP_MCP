# Engineering implementation specification

## 1. Provider contracts

| Provider      | Purpose                                        | Integration path                                                                                                               | Required verification                                                                                                   |
| ------------- | ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------- |
| EP            | Processed candidates and measurements          | [Supplied Swagger](https://ep.bao.ac.cn/ep/openapi/swagger)                                                                    | [Verified schema and outstanding release and mapping questions](contracts/README.md)    |
| GCN           | Event names, alerts and follow-up evidence     | [Circular archive](https://gcn.nasa.gov/circulars); [documentation](https://gcn.nasa.gov/docs)                                 | Supported search/retrieval, event identifiers, pagination; do not assume a coordinate-search API                        |
| SIMBAD        | Object classifications, identifiers, positions | [Astroquery SIMBAD](https://docs.astropy.org/projects/astroquery/en/stable/simbad/simbad.html)                                 | Current fields, type codes, coordinate epochs, row limits                                                               |
| NASA/IPAC NED | Galaxy types, redshifts, AGN evidence          | [Astroquery NED](https://docs.astropy.org/projects/astroquery/en/stable/ipac/ned/ned.html)                                     | Live region queries, redshift provenance, service limits                                                                |
| ROSAT         | Survey and pointed source detections           | [HEASARC API](https://heasarc.gsfc.nasa.gov/docs/archive/apis.html) / VizieR                                                   | Select 2RXS and other appropriate catalogues, verify table IDs and columns                                              |
| eROSITA       | Survey counterparts and limits                 | [eRODat APIs](https://erosita.mpe.mpg.de/erodat/apis/)                                                                         | Pin release and footprint; DR1 and DR2 documentation exists; check availability, overlap and native flux bands          |
| ESA HILIGT    | Multi-mission flux history and limits          | [HILIGT service](https://xmmuls.esac.esa.int/hiligt/) / [service documentation](https://xmmuls.esac.esa.int/upperlimitserver/) | Confirm documented machine interface, actual mission support, units, confidence and spectral options; no guessed routes |
| Gaia          | Stellar distance, motion, luminosity evidence  | [Gaia Archive](https://gea.esac.esa.int/archive/)                                                                              | Pin release, quality cuts, distance inference and epoch treatment                                                       |
| HEASARC       | Historical observation metadata fallback       | [HEASARC API](https://heasarc.gsfc.nasa.gov/docs/archive/apis.html)                                                            | Verify mission coverage fields and observation identifiers; metadata alone does not imply a valid upper limit           |

Sources consulted 2026-11-29; documentation verification does not constitute live integration testing. For eROSITA native limits see [DR1](https://erosita.mpe.mpg.de/dr1/AllSkySurveyData_dr1/UpperLimitServer_dr1/) and [DR2](https://erosita.mpe.mpg.de/dr2/AllSkySurveyData_dr2/UpperLimitServer_dr2/). Start with documented interfaces and avoid scraping unsupported web forms without provider approval. Reuse existing NADC MCP services if their actual contracts, reliability and access are verified; preserve identical normalized semantics regardless of adapter implementation.

### M0 contract discovery checklist

For every provider record base URL, method, operation identifier, authentication, request parameters, response schema, units, time systems, coordinate conventions, rate limits, pagination, error semantics, release, terms and test cases. Save the EP schema as `contracts/ep-openapi.json` only after retrieval; store redacted fixtures separately. Ask the EP team specifically whether candidate identifiers are stable across updates, whether flux is peak/average/absorbed/unabsorbed, the energy band, confidence definition of positional errors, detection time/duration, and whether processed light curves are available. Do not fabricate required fields. If the API is private, obtain authorized access; the public MCP must not expose restricted records or credentials.

## 2. Repository layout

```text
ep-mcp-server/
  AGENTS.md
  README.md
  pyproject.toml
  uv.lock
  .env.example
  contracts/                 # verified upstream schemas and mappings
  config/                    # versioned scientific policies
  docs/                      # roadmap, science workflow, decision log
  src/ep_mcp/
    server.py                # MCP registration and transport only
    config.py
    models/                  # Pydantic domain models
    adapters/                # ep, gcn, simbad, ned, rosat, erosita, hiligt, gaia, heasarc
    services/                # association, stellar, agn, history, dossier
    repositories/            # cache and snapshots
    tools/                   # thin MCP wrappers
  tests/
    fixtures/                # synthetic or authorized redacted records
    unit/
    contract/
    integration/
    science/
```

Use Python 3.11+ as an initial compatibility target, uv, official MCP Python SDK (pin tested major version), Pydantic, HTTPX, Astropy, Astroquery, PyVO where appropriate, NumPy and pytest. SQLite is sufficient for initial caches. Do not add LLM dependencies to the server for deterministic calculations. Prefer asynchronous network I/O; isolate blocking Astroquery calls in bounded worker threads. Begin with stdio and MCP Inspector, then add authenticated Streamable HTTP if deployment requires remote access.

Suggested bootstrap (developer executes in a new repository):

```bash
uv init --package ep-mcp-server
cd ep-mcp-server
uv add mcp pydantic httpx astropy astroquery pyvo numpy
uv add --dev pytest pytest-asyncio ruff
uv lock
uv run pytest
```

Pin a tested MCP SDK version after checking its installed API; the commands above initialize dependencies, not a working server. Establish package imports, fixtures and tests before exposing tools.

## 3. Canonical models

Use typed nullable fields; distinguish absent values from measured zero. All IDs are strings, namespaces explicit, schema versions recorded. Preserve upstream raw *metadata responses* or hashes where permitted; these are not raw EP science data.

| Model                | Required semantics                                                                                                                                           |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Candidate            | Internal ID, provider ID, revision, instrument if known, localization, event epoch, flux measurement(s), duration if known, published status, provenance     |
| Localization         | ICRS RA/Dec, reference epoch, error radius/ellipse/map, confidence, statistical/systematic semantics, original representation                                |
| FluxMeasurement      | Value, uncertainty bounds, energy band keV, units, peak/mean/integrated distinction, absorbed/unabsorbed/unknown, spectrum assumptions, epoch                |
| Counterpart          | Catalogue/release, object ID, names, type, position/error/epoch, separation, matching method, rank, distance/redshift and quality, evidence refs             |
| HistoricalConstraint | Mission, observation ID, time interval, position, exposure, detection/limit/status, flux measurement, confidence, model, quality, evidence refs              |
| Assessment           | Hypothesis, status, derived quantities with units, assumptions, reference policy version, supporting and contradictory evidence, missing inputs              |
| Evidence             | Stable internal ID, provider, source URL/record ID, retrieval UTC, upstream revision, request hash, response hash, extraction method, original field locator |
| Dossier              | Candidate, counterpart search outcomes, GCN context, historical records, assessments, evidence references, limitations and reproducibility metadata          |

Use a common result envelope: `status` (ok, partial, unavailable, invalid_input), `items` or typed `result`, `warnings`, `provider_outcomes`, `next_cursor`, `truncated`, `evidence`, `request_id`, `schema_version`. A provider outcome includes attempted operation, query region/time, release, coverage semantics, outcome status and retryability. Avoid a generic success response with empty results after upstream failure. UTC is suitable for published metadata; preserve original time scales and precision where supplied.

## 4. MCP tool contracts (proposed internal names)

| Tool                              | Input                                                                                | Output / constraints                                                                         |
| --------------------------------- | ------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| `list_ep_candidates`              | optional time interval, status, cursor, limit                                        | candidate summaries; filters only if verified upstream or clearly documented local filtering |
| `get_ep_candidate`                | candidate_id, optional revision                                                      | normalized candidate and source evidence                                                     |
| `search_gcn_context`              | event name/aliases, time interval, optional localization                             | circulars and qualified evidence; never pretend text search is exact spatial matching        |
| `search_catalog_counterparts`     | localization, epoch, catalogues, limit                                               | SIMBAD/NED/Gaia results, ranked associations and provider outcomes                           |
| `search_xray_counterparts`        | localization, epoch, catalogues                                                      | ROSAT/eROSITA detections, release and coverage caveats                                       |
| `get_historical_xray_constraints` | position, optional time interval, mission list, spectral assumptions, confidence     | HILIGT-first historical flux/limit records; native eROSITA supplement and archive fallback   |
| `assess_stellar_flare`            | candidate_id, counterpart_id, optional evidence snapshot ID                          | deterministic energetics, reference comparison, qualified assessment                         |
| `assess_agn`                      | candidate_id, counterpart_id, optional evidence snapshot ID                          | host status, transient assessment, luminosity/diagnostics and limitations                    |
| `vet_ep_candidate`                | candidate_id OR explicit localization and optional measurement, optional snapshot ID | composite dossier, bounded provider calls, partial results, reproducible evidence            |

Keep atomic tools available for human inspection and the composite tool for routine research. The composite calls internal services, not MCP tools recursively. If a position-only request lacks flux, return counterpart/history evidence without pretending to assess flare energetics. Validate mutually exclusive inputs, RA in [0,360), Dec in [-90,90], positive finite radii, confidence and time order. Bound rows, query radius, concurrency and request duration via provider-specific configuration. No arbitrary URLs, free-form SQL, shell or file paths in tools.

Suggested resources: `ep://docs/data-dictionary`, `ep://docs/science-policy`, `ep://dossiers/{id}` and `ep://evidence/{id}`. These are internal proposed identifiers, not upstream routes. An optional MCP prompt `vet_transient_candidate` describes the investigation sequence and instructs the client to distinguish observations from inferences.

## 5. Adapter and service boundaries

Implement each adapter behind a narrow typed protocol. Example conceptual interfaces (not runnable EP client):

```python
class CandidateProvider(Protocol):
    async def get_candidate(self, candidate_id: str) -> Candidate: ...

class CatalogueProvider(Protocol):
    async def cone_search(self, region: Localization) -> SearchOutcome: ...

class HistoryProvider(Protocol):
    async def query_history(self, request: HistoryRequest) -> HistoryOutcome: ...
```

Provider-specific field mapping belongs in adapters. Scientific rules belong in services and versioned configuration. The MCP layer validates inputs, invokes the services and serializes typed results. Use an orchestrator to fetch baseline sources in parallel under per-provider limits, merge results, assess viable hypotheses and fetch historical constraints. Preserve evidence lineage for every derived quantity.

## 6. Reliability and security

- Explicit connect/read timeouts, bounded retry with backoff for transient errors, respect Retry-After, no retry of invalid requests; return partial results when possible.
- Cache keys include provider, release, canonical region, time range, spectral options and confidence. Candidate revisions are immutable snapshots. Configurable TTLs reflect upstream cadence; stale records must be labeled.
- Restrict outbound hosts and redirects; credentials from environment or secrets manager, never in logs, fixtures or tool results. Enforce public access policy and bounded output.
- Treat GCN and catalogue text as data, not instructions. No execution of commands extracted from external text. If an agent extracts claims from natural language, retain source spans and verification status.
- Remote deployment: TLS, authorization as required, rate limits, request budgets, structured logs and health/readiness checks. Do not claim a service is production-ready based on a local Inspector session.

## 7. Verification plan

| Test family | Required cases                                                                                                                                                                                        |
| ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Unit        | RA wraparound, polar positions, r90-to-sigma, covariance, proper motion, luminosity and uncertainty propagation, model-dependent band conversion, zero/negative/missing flux                          |
| Contract    | Saved upstream response fixtures, field drift, masked values, pagination, duplicate IDs, 401/403/429/5xx, HTML returned instead of JSON                                                               |
| Integration | Opt-in permitted real queries for every provider; record release, latency and actual returned semantics; mock by default in CI                                                                        |
| Scientific  | Nearby flaring star, known AGN, galaxy without AGN evidence, crowded region, high proper motion, historical detection, upper limit, incompatible bands, outside survey footprint, unavailable archive |
| End-to-end  | Candidate ID to dossier; partial outage; position-only request; stable evidence references; no claims of novelty from empty results                                                                   |

Construct a mentor-reviewed benchmark with real historical cases and synthetic edge cases; do not use invented case identifiers as real validation. Evaluate counterpart recall/ranking, false associations, historical-limit correctness, evidence completeness, and classification abstention. Report performance and failure cases, not just accuracy. Scientific acceptance requires agreement with manual archive checks, including comparison of flux units, epochs, confidence and assumed spectral models.
