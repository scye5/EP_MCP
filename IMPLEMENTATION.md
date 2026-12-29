# EP MCP implementation

## Architecture

The [server](src/ep_mcp/server.py) exposes read-only scientific operations over local stdio or Streamable HTTP. The shared HTTPS deployment separates anonymous queries from account-bound sessions. [Deployment and authorization](docs/private-https.md)

| Component | Responsibility |
| --- | --- |
| [Configuration](src/ep_mcp/config.py) | Launch options, provider modes and access restrictions |
| [Adapters](src/ep_mcp/adapters/) | Read authorized exports, TDIC records and external archives |
| [Models](src/ep_mcp/models/) | Validate inputs and preserve units, identifiers and provenance |
| [Services](src/ep_mcp/services/) | Validate measurements, compare counterparts, collect historical evidence and assess hypotheses |
| [Tools](src/ep_mcp/tools/) | Register schemas, select permitted operations and manage session modes |
| [Repositories](src/ep_mcp/repositories/) | Store results and expose session resources |

## Data contracts

EP `id` identifies the candidate source. Preserve its native type and keep `source_id`, `so_id` and `obs_id` separate. Keep leading zeros in observation and version strings. A missing value carries different information from a measured zero.

- [EP field mappings](docs/EP_DATA_CONTRACT.md) and [upstream contracts](contracts/README.md)
- [Provider capabilities](docs/provider-capabilities.md) and [archive routing](docs/configuration.md)
- [Scientific defaults](config/scientific_defaults.yaml) and [assessment policy](SCIENTIFIC_WORKFLOW.md)

## MCP calls

The session's `tools/list` response describes the available inputs. `get_ep_products`, `search_ep_fxt` and `get_ep_ta_reviews` dispatch on `action` and validate the nested `query`. Access depends on the action and the session. [Tool reference](docs/tools_reference.md)

`vet_ep_candidate` calls scientific services directly. Provider outcomes record evidence gaps alongside usable results. Clients read large reports through `resources/read` in the originating session. [Result storage](src/ep_mcp/repositories/results.py)

## Verification

[Offline checks](CONTRIBUTING.md) cover mappings, calculations and transport behavior. Live checks require explicit access. For [remote acceptance](tests/wxt_test/DEPLOYMENT-cn.md), run `tests/wxt_test/run_http_first_five.py` against the authorized HTTPS service in export order. Review identity, measurements, archive evidence, provenance and conclusions for each record. Keep exports and reports private.
