"""Exercise the EP URL and offline TA contracts with synthetic records only."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from ep_mcp.adapters.ep import OfflineEPProvider
from ep_mcp.adapters.table import load_table
from ep_mcp.models import Provenance
from ep_mcp.models.ep_api import TAReviewHistory
from ep_mcp.models.observation import (
    ProcessedProducts,
    SourceContext,
    SourceObservation,
)
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize

ROOT = Path(__file__).resolve().parents[2]
RESOLVER = MetadataResolver(ROOT / "config/scientific_defaults.yaml")
CONTEXT = SourceContext(
    origin="synthetic contract fixture",
    release="synthetic",
    serializer="native",
    retrieved_at=datetime(2000, 1, 1, tzinfo=UTC),
    synthetic=True,
    instrument="WXT",
)


def test_ta_history_retains_native_ids_nulls_and_unmapped_values():
    provenance = Provenance(
        evidence_id="synthetic-ta-capture-1",
        provider="synthetic EP fixture",
        record_id="501",
        retrieved_at=CONTEXT.retrieved_at,
        field_locator="/",
        extraction_method="independent synthetic TA JSON capture",
    )
    rows = [
        {
            "id": 91,
            "src_id": 201,
            "ta_id": 26,
            "src_type": "source",
            "category": "synthetic",
            "classification": "possible counterpart",
            "simbad_name": "Synthetic SIMBAD label",
            "ref_flux": 1.3e-12,
            "update_date": "2000-01-01T12:07:02",
            "comments": None,
            "tags": None,
            "ta": {"id": 26, "name": "Synthetic reviewer", "email": None},
            "future_field": {"note": None, "labels": ["synthetic"]},
        },
        {"id": "00092", "src_id": None, "simbad_name": None, "ref_flux": 0},
    ]
    history = TAReviewHistory(
        candidate_id=101,
        so_id=501,
        obs_id="02000000001",
        source_id=23,
        records=rows,
        provenance=provenance,
        synthetic=True,
    )
    row, following = history.records
    assert (row.id, row.src_id, row.ta_id) == (91, 201, 26)
    assert (history.candidate_id, history.so_id, history.source_id, history.obs_id) == (
        101,
        501,
        23,
        "02000000001",
    )
    assert history.evidence_role == "supplementary_review"
    assert history.catalogue_independence == "unverified"
    assert following.id == "00092" and type(following.ref_flux) is int
    assert history.model_dump(exclude_unset=True)["records"] == rows
    assert TAReviewHistory.model_validate_json(history.model_dump_json()) == history


@pytest.mark.parametrize("url", ["javascript:alert(1)", "//other.invalid/p", "/a b"])
def test_invalid_urls_remain_only_in_native_observation(url):
    row = normalize(SourceObservation(image_url=url), CONTEXT, RESOLVER)
    assert row.products.image_url is None
    assert row.provenance.payload["image_url"] == url
    assert "products.image_url" in row.provenance.issues


def test_legacy_reference_and_absent_null_blank_links():
    old = ProcessedProducts.model_validate(
        {
            "image_url": {"field": "image_url", "url": "/synthetic-image"},
            "spectrum_url": "/synthetic-spectrum",
        }
    )
    assert old.image_url.product_type == "image_preview"
    assert old.spectrum_url.product_type == "spectrum_quicklook"
    row = normalize(
        SourceObservation(image_url=None, light_curve_url=""), CONTEXT, RESOLVER
    )
    assert row.products.image_url is row.products.light_curve_url is None
    assert row.products.spectrum_url is row.products.ta_records_url is None
    assert row.provenance.payload == {"image_url": None, "light_curve_url": ""}


def test_ta_link_preserves_direct_url_and_requires_matching_so():
    original = "/ep/api/datacenter/so/0501/ta_records"
    raw = SourceObservation(id=101, so_id="0501", source_id=23, records=original)
    row = normalize(raw, CONTEXT, RESOLVER)
    ta = row.products.ta_records_url
    assert ta.url == original and ta.so_id == "0501"
    assert ta.candidate_id == 101 and ta.source_id == 23
    assert ta.provenance.field_locator == "records"
    wrong = normalize(raw.model_copy(update={"so_id": 101}), CONTEXT, RESOLVER)
    assert wrong.products.ta_records_url is None
    assert wrong.provenance.payload["records"] == original
    assert "products.ta_records_url" in wrong.provenance.issues
    explicit = normalize(
        SourceObservation(so_id="0501", ta_records_url=original), CONTEXT, RESOLVER
    )
    assert explicit.products.ta_records_url.url == original
    assert explicit.products.ta_records_url.provenance.field_locator == "ta_records_url"


def test_offline_dataset_bands_override_only_where_supplied(tmp_path):
    def export(path, instrument, band=None):
        path.write_text(
            json.dumps(
                {
                    "context": CONTEXT.model_copy(
                        update={"instrument": instrument}
                    ).model_dump(mode="json"),
                    "records": [{"id": "001", "flux": 0}, {"id": "002", "flux": None}],
                    "measurement_metadata": band,
                }
            )
        )
        return OfflineEPProvider(path, RESOLVER).get_candidate("001")

    band = {
        "evidence": "synthetic release band metadata",
        "flux_energy_band_kev": [0.18, 5.25],
    }
    wxt = export(tmp_path / "wxt.json", "WXT", band)
    sy01 = export(tmp_path / "sy01.json", "SY01")
    default_wxt = export(tmp_path / "legacy.json", "WXT")
    assert wxt.metadata["flux_energy_band_kev"].value == [0.18, 5.25]
    assert wxt.metadata["flux_energy_band_kev"].status == "confirmed"
    assert wxt.metadata["flux_energy_band_kev"].evidence == band["evidence"]
    assert wxt.provenance.measurement_metadata == band
    assert wxt.photometry.flux == 0
    assert wxt.metadata["flux_statistic"].value is None
    assert wxt.metadata["flux_absorption"].value is None
    assert sy01.metadata["flux_energy_band_kev"].value is None
    assert default_wxt.metadata["flux_energy_band_kev"].value == [0.1, 6.0]
    assert default_wxt.metadata["flux_energy_band_kev"].status == "inferred"
    path = tmp_path / "dataset.csv"
    path.write_text("id,flux\n001,3e-12\n")
    (row,) = load_table(
        path,
        CONTEXT,
        RESOLVER,
        measurement_metadata=MeasurementMetadata.model_validate(band),
    )
    assert row.metadata["flux_energy_band_kev"] == wxt.metadata["flux_energy_band_kev"]


@pytest.mark.parametrize("band", [(0, 6), (3, 2), (True, 6), (0.1, float("inf"))])
def test_invalid_dataset_bands_are_rejected(band):
    with pytest.raises(ValidationError):
        MeasurementMetadata(
            evidence="synthetic malformed metadata", flux_energy_band_kev=band
        )
