"""Exercise both wire-size and cache limits for compressed MCP details."""

from ep_mcp.repositories.results import ResultStore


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
