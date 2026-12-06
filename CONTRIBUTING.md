# Contributing

Consult the [EP field contract](docs/EP_DATA_CONTRACT.md) and [provider notes](docs/provider-capabilities.md) before changing a mapping. Document scientific assumptions, cite their sources and test the resulting behavior with offline fixtures.

Use clearly labelled synthetic inputs for new tests. Before adding an observed capture or document, confirm that capture and redistribution are authorized, minimize the excerpt, and preserve source attribution and retrieval provenance. Keep credentials, local exports, raw data and restricted dossiers outside the checkout. Send vulnerability reports privately. [Reporting procedure](SECURITY.md#report-a-security-issue)

Run the locked checks from the source directory.

```sh
uv sync --frozen
uv run pytest -q
uv run ruff check .
uv run mypy --strict src/
git diff --check
```

Use opt-in live tests only with the necessary permission, request budget and data-sharing scope. Report which endpoint, release and case you verified. For scientific changes, preserve original units and uncertainty, add coverage for the changed mapping or calculation, and request maintainer review before proposing any population threshold.
