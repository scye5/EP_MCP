# EP authentication and access

The default stdio server uses synthetic fixtures. Offline exports, local metadata and product-reference validation, and anonymous quick-look HEAD checks also work without EP credentials. `ep://capabilities` reports the effective candidate source, whether a local snapshot is present, and the current state of optional live candidate metadata.

## Local credential injection

Enable live candidate metadata explicitly with `--ep-mode live` and configure an observation window. A trusted local launcher can inject a pre-issued TDIC token into the dedicated server process as `EP_TDIC_TOKEN`. If the actual expiry is known, inject `EP_TDIC_TOKEN_EXPIRES_AT` as a timezone-aware ISO 8601 timestamp. Embedders pass a per-connection `EPCredential` to `open_server`. The embedding interface takes its credentials solely from that argument.

Keep credentials in the local launcher's secret injection mechanism. The server consumes the live process variables, keeps the secret in memory for the connection, and sends the token in the `tdic-token` header only to the fixed TDIC HTTPS origin. The auth client disables cookies, redirects and environment proxy settings. Account data, tokens and auth response bodies are excluded from MCP results, dossiers and application logs. MCP tool schemas contain no credential input. The server rejects credential arguments and reflections of the injected token.

Use one dedicated process and stdio connection for each authorized user. An authenticated server instance accepts a single connection, including when embedded. Protected result storage belongs to that instance and is separate from credential-free results. Restrict host access to the process, its environment and its stdio. TDIC issuance, renewal and upstream revocation remain the account owner's responsibility.

## Expiry and loss of authorization

Protected MCP candidate tools and protected result reads verify the TDIC account and WXT permission with `check_auth`. Candidate investigations check again before publication. The local expiry also applies before publication. A verified loss of authorization, an identity change, or local expiry disables the protected snapshot and removes its cached results. Treat `revoked` as local withdrawal following an upstream denial or change. TDIC's rejection can group remote expiry, revocation and eligibility failures together. Previously delivered results remain with the receiving client.

Missing or invalid credentials, failed verification and temporary network errors leave credential-free operations available. Candidate tools fall back to an explicitly supplied usable offline export or an empty local candidate source. Public position and archive tools retain their own access settings. A new live connection can receive a newly issued credential from the local launcher. The MCP authentication boundary covers processed candidate metadata. Quick-look and TA references remain URL metadata, with anonymous HEAD validation available independently. [EP interface verification](docs/API_VERIFICATION.md#m614-optional-authentication-boundary)
