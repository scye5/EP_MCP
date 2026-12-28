"""Synthetic linkage tests for archive and PHA evidence."""

import pytest

from ep_mcp.models import Provenance
from ep_mcp.models.tdic import ProcessedProduct, ProductMetadataQuery, TDICRead
from ep_mcp.services.tdic_spectral_audit import audit_spectral_products

SELECTOR = dict(instrument="FXT", obs_id="01234567890", detnam="FXTA", version="03")
PROVENANCE = Provenance(
    provider="synthetic test",
    record_id="test",
    evidence_id="fixture",
    field_locator="fixture",
    extraction_method="synthetic",
    retrieved_at="2000-01-01T00:00:00Z",
)


@pytest.mark.parametrize(
    ("ref", "version", "status"),
    [
        ("fixture.arf", "03", "explicit_reference"),
        ("none", "03", "missing_reference"),
        ("different.arf", "03", "different_reference"),
        ("fixture.arf", "04", "conflicting_selector"),
    ],
)
def test_response_links_have_independent_outcomes(ref, version, status):
    reads = {}
    for typ in ("PHA", "ARF", "RMF"):
        product_id = typ.lower()
        name = f"fixture.{product_id}"
        item = dict(
            SELECTOR,
            level=3,
            archive_version="3ac",
            filename=name,
            product_id=product_id,
        )
        if typ == "ARF":
            item["version"] = version
        reads[f"FXT_{typ}_metadata"] = TDICRead(
            query=ProductMetadataQuery(product_id=product_id),
            native={"data": [item]},
            provenance=PROVENANCE,
            synthetic=True,
        )
        reads[f"FXT_{typ}_sample"] = TDICRead(
            query=ProcessedProduct(**SELECTOR, product_type=typ, product_id=product_id),
            native={
                "data": [item],
                "table": {"header": {"ANCRFILE": ref, "RESPFILE": "fixture.rmf"}},
            },
            provenance=PROVENANCE,
            content_provenance=PROVENANCE,
            synthetic=True,
        )

    audit = audit_spectral_products(reads)
    assert audit.arf.status == status
    assert audit.rmf.status == "explicit_reference"
    assert audit.source_extraction == "unverified"
    if version == "03":
        assert audit.arf.selector_matches is True
    reads["FXT_ARF_sample"].content_provenance = None
    assert audit_spectral_products(reads).arf.status == "unverified_product"


@pytest.mark.parametrize(
    ("response_header", "status", "modes"),
    [
        ({"CBD10001": "DATAMODE(LW)"}, "mismatch", ["LW"]),
        ({"CBD30001": "datamode(FF)"}, "match", ["FF"]),
        ({"DATAMODE": "FF", "CBD10001": "DATAMODE(LW)"}, "ambiguous", ["FF", "LW"]),
        ({"CBD10001": "GRADE(0-12)"}, "unknown", []),
    ],
)
def test_response_mode_checks_native_calibration_selector(
    response_header, status, modes
):
    from ep_mcp.services.tdic_spectral_audit import _compare_modes

    audit = _compare_modes(
        {"header": {"DATAMODE": "FF"}},
        {"axes": {"incident_energy": {"header": response_header}}},
    )
    assert audit.pha_modes == ["FF"]
    assert audit.response_modes == modes
    assert audit.status == status


def test_matching_file_reference_does_not_clear_mode_conflict():
    reads = {}
    for typ in ("PHA", "RMF"):
        item = dict(
            SELECTOR,
            level=3,
            archive_version="3ac",
            filename=f"sample.{typ.lower()}",
            product_id=typ,
        )
        reads[f"FXT_{typ}_metadata"] = TDICRead(
            query=ProductMetadataQuery(product_id=typ),
            native={"data": [item]},
            provenance=PROVENANCE,
            synthetic=True,
        )
        native = {"data": [item]}
        if typ == "PHA":
            native["table"] = {"header": {"DATAMODE": "FF", "RESPFILE": "sample.rmf"}}
        else:
            native["response"] = {
                "axes": {"incident_energy": {"header": {"CBD10001": "DATAMODE(LW)"}}}
            }
        reads[f"FXT_{typ}_sample"] = TDICRead(
            query=ProcessedProduct(**SELECTOR, product_type=typ, product_id=typ),
            native=native,
            provenance=PROVENANCE,
            content_provenance=PROVENANCE,
            synthetic=True,
        )
    link = audit_spectral_products(reads).rmf
    assert link.status == "explicit_reference"
    assert link.fit_compatibility == "mode_conflict"
