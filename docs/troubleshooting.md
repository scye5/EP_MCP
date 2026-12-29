# Troubleshooting

| Symptom | What to check |
| --- | --- |
| Only public tools appear remotely | Check the endpoint and OAuth or Bearer authorization. Reconnect and call `tools/list`. [Renew an expired binding](private-https.md). |
| uv or the executable is missing | Run the installation commands from the checkout. Use the absolute executable path in the client's configuration and the appropriate `.venv` scripts directory for your platform. |
| The terminal appears idle or the client cannot initialize | The process waits for MCP messages over stdio. Configure the client to launch it directly. Read JSON diagnostics from stderr. |
| An offline export fails at startup | Check the absolute file path, file permissions and `context` and `records` structure against the [example snapshot](examples/candidates.json). |
| Live startup reports a configuration error | Verify both bounds are timezone-aware whole seconds and span a positive interval of at most three days. If supplying a cone, supply all three fields. |
| Optional TDIC access is missing, expired, revoked or denied | Read `ep://capabilities`. Use an authorized offline export or fixture mode. For renewed access, restart through the trusted local launcher with the renewed authorization. |
| A result says `partial` or `unavailable` | Inspect each provider's outcome and archive mode. A timeout, restricted reference, row cap or missing matching input can leave useful evidence alongside an incomplete result. |
| ATel reports an access restriction | ATel can return a denial page with HTTP 200. The server pauses ATel requests for five minutes or the longer delay requested by ATel. If the denial persists, follow the site's directions for contacting its editor. [ATel policies](https://www.astronomerstelegram.org/?inform=) |
| A result URI is unavailable | Reopen it within the same connection before it expires on eviction or shutdown. A new Inspector CLI invocation creates a new connection. |
| One exposure or flux is absent | Open the detailed report and inspect the nullable field, provenance and assumptions. An unresolved measurement or inaccessible product is a scientific input limitation. |

For a software report, reproduce with `SIM-001` and include the software version, command without secrets and a redacted diagnostic. Use the private procedure for suspected exposure of credentials or private data. [Installation](../INSTALLATION.md) · [Security reporting](../SECURITY.md#report-a-security-issue)
