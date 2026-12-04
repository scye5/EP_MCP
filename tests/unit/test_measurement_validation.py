"""Credential-free EP measurement contract, schema and compatibility checks."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from ep_mcp.adapters.ep import FixtureEPProvider
from ep_mcp.models.metadata_validation import MetadataCheck, MetadataValidationReport
from ep_mcp.models.observation import Observation, SourceContext, SourceObservation
from ep_mcp.services.measurement_validation import (
    validate_ep_metadata,
    validate_observation_metadata,
)
from ep_mcp.services.metadata import MetadataResolver

CONTEXT = SourceContext(
    origin="synthetic M6.1.1 metadata fixtures",
    release="synthetic-v1",
    serializer="native",
    instrument="WXT",
    retrieved_at=datetime(2000, 1, 1, tzinfo=UTC),
    synthetic=True,
)
POLICY = Path(__file__).resolve().parents[2] / "config" / "scientific_defaults.yaml"


def test_default_validation_preserves_raw_ids_and_original_measurements(monkeypatch):
    monkeypatch.delenv("EP_TDIC_TOKEN", raising=False)
    native = {
        "id": 7,
        "source_id": 7,
        "so_id": "00007",
        "obs_id": "00001",
        "ra": 0,
        "dec": -90,
        "pos_err": "3.5000",
        "obs_time": "2000-01-01T01:00:00.1200+01:00",
        "flux": "-1.2300e-12",
        "exp_time": 0,
        "frac_flux": 100,
    }
    report = validate_ep_metadata(SourceObservation.model_validate(native), CONTEXT)
    checks = report.checks
    assert report.valid and report.provenance.context.synthetic
    assert report.provenance.payload == native
    assert checks["identity.id"].value == checks["identity.source_id"].value == "7"
    assert checks["identity.so_id"].value == "00007"
    assert checks["identity.obs_id"].value == "00001"
    assert checks["metadata.candidate_id_persistence"].status == "mentor_confirmed"
    assert checks["metadata.coordinate_reference"].value == "equatorial J2000"
    assert checks["metadata.coordinate_epoch"].status == "unresolved"
    assert checks["metadata.coordinate_epoch"].value is None
    assert checks["localization.pos_err"].unit == "arcmin"
    assert checks["localization.pos_err"].locator == "payload.pos_err"
    assert checks["localization.reported_radius_arcsec"].value == 210
    assert checks["localization.reported_radius_arcsec"].status == "derived"
    assert checks["metadata.adopted_radius_arcsec"].value == 210
    assert checks["metadata.adopted_radius_arcsec"].status == "mentor_confirmed"
    assert checks["metadata.general_ep_flux_energy_range_kev"].value == [0.01, 6.0]
    assert checks["photometry.flux"].value == -1.23e-12
    assert checks["photometry.flux"].unit == "erg cm^-2 s^-1"
    assert checks["timing.obs_time"].value == "2000-01-01T00:00:00.120000Z"
    assert checks["timing.exp_time"].value == 0
    assert checks["activity.frac_flux"].value == 100
    Draft202012Validator(MetadataValidationReport.model_json_schema()).validate(
        report.model_dump(mode="json")
    )
    assert (
        MetadataValidationReport.model_validate_json(report.model_dump_json()) == report
    )


def test_missing_null_blank_and_inferred_measurements_stay_distinct():
    report = validate_ep_metadata(
        SourceObservation(
            id="synthetic", ra=None, flux=None, exp_time="", pos_err=None
        ),
        CONTEXT,
        {"evidence": "synthetic sidecar", "flux_energy_band_kev": None},
    )
    checks = report.checks
    assert report.valid
    for field, presence in {
        "photometry.flux": "null",
        "timing.exp_time": "blank",
        "timing.obs_time": "missing",
        "localization.ra": "null",
        "localization.dec": "missing",
        "localization.reported_radius_arcsec": "null",
    }.items():
        assert (checks[field].status, checks[field].presence, checks[field].value) == (
            "unresolved",
            presence,
            None,
        )
    band = checks["metadata.flux_energy_band_kev"]
    assert (band.status, band.presence, band.value, band.inferred_value) == (
        "inferred",
        "null",
        None,
        [0.5, 4.0],
    )
    for field in (
        "flux_statistic",
        "flux_absorption",
        "physical_duration",
        "pos_err_confidence_definition",
    ):
        assert checks[f"metadata.{field}"].value is None
        assert checks[f"metadata.{field}"].status == "unresolved"
    assert checks["metadata.pos_err_containment_probability"].value is None
    assert checks["metadata.pos_err_containment_probability"].inferred_value == 0.90
    assert report.provenance.measurement_metadata["flux_energy_band_kev"] is None
    other = validate_ep_metadata(
        SourceObservation(), CONTEXT.model_copy(update={"instrument": "SY01"})
    )
    assert other.checks["metadata.flux_energy_band_kev"].inferred_value is None
    assert other.checks["metadata.flux_energy_band_kev"].status == "unresolved"
    assert "metadata.adopted_radius_arcsec" not in other.checks


@pytest.mark.parametrize(
    ("serializer", "instrument", "raw_value", "native_unit", "arcsec"),
    [
        ("native", "WXT", 3.5, "arcmin", 210),
        ("NotebookQuickToolSO", "WXT", 3.5, "arcsec", 3.5),
        ("NotebookQuickToolSO", "SY01", 0, "arcsec", 0),
        ("unknown", "WXT", 3.5, None, None),
    ],
)
def test_positional_error_does_not_take_its_unit_from_the_adopted_radius(
    serializer, instrument, raw_value, native_unit, arcsec
):
    report = validate_ep_metadata(
        SourceObservation(pos_err=raw_value),
        CONTEXT.model_copy(update={"serializer": serializer, "instrument": instrument}),
    )
    assert report.valid
    assert report.checks["localization.pos_err"].unit == native_unit
    assert report.checks["localization.reported_radius_arcsec"].value == arcsec


@pytest.mark.parametrize(
    ("native", "target"),
    [
        ({"id": True}, "identity.id"),
        ({"source_id": -1}, "identity.source_id"),
        ({"so_id": "12\n34"}, "identity.so_id"),
        ({"obs_id": " 001"}, "identity.obs_id"),
        ({"ra": 360, "dec": 0}, "localization.ra"),
        ({"ra": 0, "dec": -90.001}, "localization.dec"),
        ({"pos_err": -0.1}, "localization.pos_err"),
        ({"pos_err": "1e307"}, "localization.reported_radius_arcsec"),
        ({"flux": "NaN"}, "photometry.flux"),
        ({"flux": "1e309"}, "photometry.flux"),
        ({"frac_flux": 100.01}, "activity.frac_flux"),
        ({"obs_time": "2000-02-30T00:00:00"}, "timing.obs_time"),
        ({"obs_time": "2000-01-01?00:00:00"}, "timing.obs_time"),
        ({"obs_time": "2000-01-01"}, "timing.obs_time"),
        ({"obs_time": "2000-01-01T00:00:00+05:99"}, "timing.obs_time"),
        ({"exp_time": -1}, "timing.exp_time"),
    ],
)
def test_invalid_native_values_are_attributed(native, target):
    report = validate_ep_metadata(SourceObservation.model_validate(native), CONTEXT)
    assert not report.valid
    check = report.checks[target]
    assert check.status == "invalid" and check.value is None
    assert check.presence == "present"
    assert report.provenance.payload == native


def test_explicit_band_unit_and_epoch_are_preserved_with_evidence():
    sidecar = {
        "evidence": "synthetic dataset calibration note",
        "coordinate_epoch": {"value": "2016.0", "format": "jyear", "scale": "TCB"},
        "flux_unit": "erg / (cm2 s)",
        "exposure_unit": "seconds",
        "flux_energy_band_kev": [0.02, 5.5],
        "flux_statistic": "mean",
        "flux_absorption": "unabsorbed",
        "physical_duration": 7,
        "pos_err_containment_probability": 0.7,
        "pos_err_confidence_definition": "synthetic circular containment",
    }
    report = validate_ep_metadata(
        SourceObservation(ra=359.9999, dec=90, frac_flux=0, flux=0, exp_time=1),
        CONTEXT,
        sidecar,
    )
    assert report.valid
    assert report.provenance.measurement_metadata == sidecar
    for field in (
        "coordinate_epoch",
        "flux_energy_band_kev",
        "flux_statistic",
        "flux_absorption",
        "physical_duration",
        "pos_err_containment_probability",
        "pos_err_confidence_definition",
    ):
        assert report.checks[f"metadata.{field}"].value == sidecar[field]
        assert report.checks[f"metadata.{field}"].status == "confirmed"
        assert report.checks[f"metadata.{field}"].evidence == sidecar["evidence"]
    assert report.checks["photometry.flux"].value == 0
    assert report.checks["photometry.flux"].unit == "erg cm^-2 s^-1"
    assert report.checks["metadata.exposure_unit"].value == "s"


@pytest.mark.parametrize("band", [[0, 6], [6, 0.01], [0.5], [True, 4], [0.2, "inf"]])
def test_invalid_band_does_not_suppress_valid_siblings_or_use_fallback(band):
    report = validate_ep_metadata(
        SourceObservation(flux=0),
        CONTEXT,
        {
            "evidence": "synthetic sidecar",
            "flux_energy_band_kev": band,
            "flux_statistic": "peak",
        },
    )
    assert not report.valid
    result = report.checks["metadata.flux_energy_band_kev"]
    assert result.status == "invalid" and result.value is result.inferred_value is None
    assert report.provenance.measurement_metadata["flux_energy_band_kev"] == band
    assert report.checks["metadata.flux_statistic"].value == "peak"
    assert report.checks["photometry.flux"].value == 0


def test_explicit_incompatible_conventions_leave_native_values_available():
    sidecar = {
        "evidence": "synthetic conflicting units",
        "coordinate_reference": "equatorial B1950",
        "coordinate_epoch": {"value": "2020-02-30", "format": "iso"},
        "observation_time_scale": "TT",
        "flux_unit": "W / m2",
        "exposure_unit": "ks",
    }
    report = validate_ep_metadata(
        SourceObservation(
            ra=15, dec=0, flux=1, obs_time="2000-01-01T00:00:00", exp_time=5
        ),
        CONTEXT,
        sidecar,
    )
    assert not report.valid
    for key in sidecar.keys() - {"evidence"}:
        assert report.checks[f"metadata.{key}"].status == "invalid"
    for field in (
        "localization.ra",
        "localization.dec",
        "photometry.flux",
        "timing.exp_time",
        "timing.obs_time",
    ):
        assert report.checks[field].status == "invalid"
        assert report.checks[field].value is None
    assert report.provenance.measurement_metadata["flux_unit"] == "W / m2"
    assert report.provenance.payload["flux"] == 1


def test_unattributed_declarations_are_invalid_and_native_values_are_retained():
    report = validate_ep_metadata(
        SourceObservation(flux=None),
        CONTEXT,
        {"flux_unit": "ct / s", "flux_energy_band_kev": [1, 3]},
    )
    assert not report.valid
    assert report.checks["metadata.evidence"].presence == "missing"
    assert report.checks["metadata.evidence"].status == "invalid"
    assert report.checks["metadata.flux_unit"].status == "invalid"
    assert report.checks["photometry.flux"].status == "unresolved"
    assert report.provenance.measurement_metadata["flux_energy_band_kev"] == [1, 3]


def test_audit_detects_conflicting_snapshot_identity_radius_and_provenance():
    resolver = MetadataResolver(POLICY)
    row = FixtureEPProvider(resolver).get_candidate("SIM-001")
    assert row is not None
    legacy = Observation.model_validate_json(row.model_dump_json())
    assert legacy == row and validate_observation_metadata(legacy).valid
    row.identity.id = "another-candidate"
    assert row.localization.reported_radius_arcsec is not None
    row.localization.reported_radius_arcsec.value = 210
    row.provenance.locators["timing.obs_time"] = "so_id"
    row.provenance.payload["exp_time"] = 42
    report = validate_observation_metadata(row)
    assert not report.valid
    assert report.checks["identity.id"].status == "invalid"
    assert report.checks["localization.reported_radius_arcsec"].status == "invalid"
    assert report.checks["provenance"].status == "invalid"
    assert "row digest" in report.checks["provenance"].evidence
    assert "locator" in report.checks["provenance"].evidence


def test_validation_schema_rejects_inferred_measurement_substitution():
    with pytest.raises(ValidationError, match="only resolved checks"):
        MetadataCheck(
            status="inferred", presence="missing", value=0.90, evidence="policy"
        )
