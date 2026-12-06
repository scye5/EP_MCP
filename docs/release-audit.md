# EP MCP beta verification report

[中文版](release-audit-cn.md)

**Scope as of 6 December 2026.** The proposed beta, `0.1.0b1`, has been tested as a local stdio service for inspecting processed Einstein Probe candidates. The default workflow can run with synthetic data and no EP credentials. Public distribution still requires a project license, confirmation of redistribution rights for the selected materials, and verification of a private security-reporting channel accessible to new users.

## What was tested

| Check                              | Result and scope                                                                                                                                                                                                                                                            |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Offline regression suite, December | 459 passed and 31 skipped. Ruff passed. The two field-mapping checks compared the documented field names with the archived 17-field serializer and 45-field export inventory.                                                                                               |
| Earlier compatibility checks       | On Linux x86-64, CPython 3.11.18, 3.12.16 and 3.14.4 each passed 459 tests with 31 skipped. A clean source installation on 3.12.16 passed 455 with 35 skipped. Four additional checks required optional local data. The 6 December run did not repeat this platform matrix. |
| Earlier MCP client checks          | MCP Python SDK 1.30.0 exercised all ten default tools and retrieved reports within the same connection. MCP Inspector CLI 2.17.0 discovered all ten tools and returned the expected `partial` measurement report for synthetic candidate `SIM-001`.                         |

The checks used fixtures, offline replays and simulated provider responses. Live provider availability, other operating systems and other MCP clients remain unverified. The results describe the tested source revisions. A final distribution package still needs its own installation check. [Installation guide](../INSTALLATION.md)

## Data access and interpretation

Each stdio connection has its own in-memory result store. Optional TDIC access is disabled by default. When enabled, a live archive query can disclose the requested position, name or time window to the provider. A client can retain a retrieved report after the server exits. [Security and access](../SECURITY.md)

The adopted WXT search radius of 210 arcseconds is a project convention. The original positional error and its unit are retained separately. The radius alone establishes no containment probability. Missing flux statistics, absorption conventions or compatible historical measurements can leave a scientific assessment incomplete. The audit does not establish population-level classification accuracy. [Data sources](data_sources.md) · [Scientific limitations](limitations.md)
