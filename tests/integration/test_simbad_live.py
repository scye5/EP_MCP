"""Bounded read-only requests to the CDS-listed IDIA mirror when enabled."""

import os

import pytest

from ep_mcp.adapters.simbad import SimbadProvider


@pytest.mark.skipif(os.getenv("EP_SIMBAD_LIVE") != "1", reason="set EP_SIMBAD_LIVE=1")
def test_live_name_and_cone():
    provider = SimbadProvider(limit=10, timeout=30, retries=0)
    named = provider.resolve_name("HD 283750")
    assert named.status == "ok", named.detail
    star = next(row for row in named.matches if row.matched_id == "HD 283750")
    assert star.ra is not None and star.dec is not None and star.coo_bibcode
    nearby = provider.cone_search(star.ra, star.dec, 5 / 3600)
    assert nearby.status == "ok", nearby.detail
    assert any(
        row.oid == star.oid
        and row.separation_arcsec is not None
        and row.separation_arcsec < 0.001
        for row in nearby.matches
    )

    empty = provider.resolve_name("EP-MCP fixture nonexistent identifier")
    assert empty.status == "empty" and not empty.matches, empty.detail
