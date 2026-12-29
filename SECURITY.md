# Security and data access

## Shared HTTPS service

Enter TDIC credentials only on a trusted authorization page. Use client OAuth or a personal Bearer key. Keep secrets out of prompts. Closing a session can leave the account binding active. Revoke all linked sessions on the authorization page or with authenticated `DELETE /tdic-session`. [Access guide](docs/private-https.md)

## Local operation

EP defaults to offline. Docker and HTTP default to live archives, local stdio to offline archives. Offline exports, local metadata and product-reference validation, and anonymous quick-look HEAD checks also work without EP credentials. `ep://capabilities` reports the effective candidate source, whether a local snapshot is present, and the current state of optional live candidate metadata.

## Local credential injection

Run `ep-mcp login` in a local terminal and enter your TDIC email and API password. Password input is hidden. The command requests a token from the fixed HTTPS origin with `POST /ep/api/get_tokenp` and checks it separately without cookies via `GET /ep/api/check_auth`. Failed logins leave the previous account in place. Log out before switching accounts. Keep passwords out of chat, tool arguments and MCP configuration.

Add `--tdic-session` to the stdio launch arguments. This stdio-only option takes precedence over environment injection and never falls back to another credential. One token is stored per OS account. Linux, WSL and macOS use a plaintext file at `~/.ep-mcp/tdic-token` (directory 0700, file 0600). Native Windows uses Credential Manager. Log in and run the server in the same environment. Exclude the directory from syncing and sharing. Local administrators and same-user processes may still access the token.

Log in again and restart the connection after expiry. The server does not store passwords, renew tokens or infer expiry times. Stop existing processes and run `ep-mcp logout` to remove the local copy. Upstream revocation is separate. Live candidate mode still requires an observation window.

Legacy launchers may inject `EP_TDIC_TOKEN` and an optional timezone-aware ISO 8601 `EP_TDIC_TOKEN_EXPIRES_AT`. Embedders supply an explicit per-connection `EPCredential` to `open_server`.

The server consumes the live process variables, keeps the secret in memory for the connection, and sends the token in the `tdic-token` header only to the fixed TDIC HTTPS origin. The auth client disables cookies, redirects and environment proxy settings. Account data, tokens and auth response bodies are excluded from MCP results, dossiers and application logs. MCP tool schemas contain no credential input. The server rejects credential arguments and reflections of the injected token.

Use one dedicated process and stdio connection for each authorized user. Every server instance accepts a single connection, including when embedded. Protected result storage belongs to that instance and is separate from credential-free results. Restrict host access to the process, its environment and its stdio. TDIC issuance, renewal and upstream revocation remain the account owner's responsibility.

## Expiry and loss of authorization

Protected MCP candidate tools and protected result reads verify the TDIC account and WXT permission with `check_auth`. Candidate investigations check again before publication. The local expiry also applies before publication. A verified loss of authorization, an identity change, or local expiry disables the protected snapshot and removes its cached results. Treat `revoked` as local withdrawal following an upstream denial or change. TDIC's rejection can group remote expiry, revocation and eligibility failures together. Previously delivered results remain with the receiving client.

Missing or invalid credentials, failed verification and temporary network errors leave credential-free operations available. Candidate tools fall back to an explicitly supplied usable offline export or an empty local candidate source. Public position and archive tools retain their own access settings. A new live connection can receive a newly issued credential from the local launcher. The MCP authentication boundary covers processed candidate metadata. Quick-look and TA references remain URL metadata, with anonymous HEAD validation available independently.

## Network requests and data handling

The supported transports are local stdio and Streamable HTTP. Native listeners default to loopback. Docker requires direct TLS by default. External listeners require TLS and authentication. [Multi-user HTTPS](docs/private-https.md) requires personal keys and optionally restricts source networks, with temporary in-memory TDIC delegation. Public HTTP archive mode has no private EP credential or local export. A private real-export or live EP HTTP instance requires a separate server access token on every request. Legacy single-owner live HTTP uses one service owner's TDIC authorization, and each MCP session has separate provider and result contexts. For that mode operate a dedicated private instance for each authorized owner, and give the access token only to authorized clients. Managed public hosting requires separate gateway authorization and review. Keep exports and dossiers inside the client's authorized trust domain. The server writes diagnostics to stderr and holds detailed results in connection-local memory. It clears result storage at shutdown, and detaches protected results after authorization loss. A client can independently retain tool responses, resource contents and its own logs. Keep private observations out of public issue reports. A preserved native row can contain private science metadata or free text supplied by its producer.

TDIC and anonymous EP availability checks use a fixed HTTPS origin and disable cookies, redirects and environment proxies. Only validated EP preview and TA record paths are eligible for anonymous HEAD checks. Caller-supplied URLs never select an archive host. The MCP server never uses the HEAD check to fetch a science-product body or TA JSON body. The separate, authorized Python-only endpoints documented under M5.2.1 are outside the public MCP interface.

Public archive clients use configured provider origins, bounded time and response budgets, and provider-specific spacing, row limits or retries. The main archive transport requests identity encoding and rejects unexpected content encoding before reading a body. Its redirects are disabled. Public archive clients can honor the user environment's proxy settings. Enable live archive calls only for queries approved for disclosure to their respective providers.

## Report a security issue

Use the repository's Security tab and **Report a vulnerability** if private reporting is enabled. If the button is unavailable, use the private channel through which the project maintainer provided access. Send the affected version, impact and steps using synthetic inputs or sanitized metadata. Keep credentials, raw exports and private dossiers out of issue bodies, attachments and public logs. If a TDIC credential may have been exposed, have its owner revoke it with EP and use the private reporting path. Coordinate any public disclosure with the maintainer. [GitHub private vulnerability reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository)
