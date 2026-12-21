"""Exercise both wire-size and cache limits for compressed MCP details."""

import hashlib
import json

import pytest

from ep_mcp.repositories.results import ResultStore, page_count, result_page


def test_result_pages_round_trip_unicode():
    payload = json.dumps({"rows": ['科学"\\☀'] * 3000}, ensure_ascii=False)
    pages = [result_page(payload, "snapshot", i) for i in range(1, page_count(payload) + 1)]
    assert "".join(str(page["text"]) for page in pages) == payload
    assert all(page["sha256"] == hashlib.sha256(payload.encode()).hexdigest() for page in pages)
    assert pages[0]["next_uri"] == "ep://results/snapshot/pages/2"
    assert pages[-1]["next_uri"] is None
    with pytest.raises(ValueError):
        result_page(payload, "snapshot", len(pages) + 1)


def test_compressible_dossier_exceeds_old_entry_limit_and_round_trips():
    store = ResultStore(max_bytes=512, max_result_bytes=4096, capacity=1)
    dossier = '{"source":"Gaia","provenance":"科学"}' * 100
    assert len(dossier.encode()) > 512
    key = store.save(dossier)
    assert key and store.read(key) == dossier
    assert store.save("a" * 4097) is None
    assert store.contains(key)
    other = store.save("new dossier")
    assert other and store.read(other) == "new dossier"
    assert not store.contains(key)
