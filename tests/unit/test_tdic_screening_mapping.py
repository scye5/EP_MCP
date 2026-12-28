"""The live Demo C mapper preserves catalogue identity and measured Gaia fields."""

from datetime import UTC, datetime

import pytest

from ep_mcp.models import Provenance, ProviderOutcome
from ep_mcp.models.archive import ArchiveQueryResult, CatalogueSourceCount, Counterpart, EquatorialPosition
from ep_mcp.models.observation import Identity, Observation
from ep_mcp.services.association import Association, PositionEstimate
from ep_mcp.services.tdic_screening import catalogue_entry, density_evidence, is_ned_transient_self


def test_gaia_rows_share_a_response_digest_but_remain_distinct():
    entries = []
    for record_id in ("1", "2"):
        row = Counterpart(
            original={"parallax": -0.5, "phot_g_mean_mag": 17.0, "ruwe": None},
            provenance=[Provenance(
                evidence_id="same-response", provider="Gaia", record_id=record_id,
                retrieved_at=datetime(2026, 1, 1, tzinfo=UTC), field_locator=record_id,
                extraction_method="test catalogue row",
            )],
        )
        estimate = PositionEstimate(
            source=row, icrs=EquatorialPosition(ra_deg=30, dec_deg=6, frame="ICRS"),
            catalogue_covariance_arcsec2=(0.0004, 0.0, 0.0009) if record_id == "1" else None,
        )
        entry = catalogue_entry(Association(identifiers=[record_id], measurements=[estimate]))
        assert entry is not None and entry.gaia is not None
        assert entry.gaia.parallax_mas == -0.5
        assert entry.gaia.ruwe is None
        entries.append(entry)
    assert entries[0].entry_id != entries[1].entry_id
    assert entries[0].pos_error_arcsec == pytest.approx(0.03)
    assert entries[1].pos_error_arcsec is None


def test_density_requires_complete_matching_cone_as_well_as_complete_count():
    evidence = Provenance(
        evidence_id="count", provider="Gaia", record_id="TAP",
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC), field_locator="TABLE",
        extraction_method="test source count",
    )
    matching = ArchiveQueryResult[Counterpart](
        request_id="cone", outcome=ProviderOutcome(
            provider="Gaia", operation="cone_search", query={}, status="empty",
        ),
    )
    count = ArchiveQueryResult[CatalogueSourceCount](
        request_id="count", outcome=ProviderOutcome(
            provider="Gaia", operation="screening_source_count", query={}, status="ok",
        ),
        items=[CatalogueSourceCount(count=25, provenance=[evidence])],
    )
    assert density_evidence(count, matching).sources_per_deg2 == 100.0
    partial = matching.model_copy(update={"truncated": True})
    assert density_evidence(count, partial).sources_per_deg2 is None


def test_ned_self_exclusion_requires_transient_name_identity():
    obs = Observation.model_construct(identity=Identity(ep_name="EP241021a"))
    raw = Counterpart(
        name="EP 241021A",
        provenance=[Provenance(
            evidence_id="ned", provider="NED", record_id="EP 241021A",
            retrieved_at=datetime(2026, 1, 1, tzinfo=UTC), field_locator="row",
            extraction_method="test catalogue row",
        )],
    )
    assert is_ned_transient_self(raw, obs)
    assert not is_ned_transient_self(raw.model_copy(update={"name": "WISEA J015523.94+055711.9"}), obs)
