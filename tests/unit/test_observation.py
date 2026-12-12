import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from ep_mcp.adapters.ep import FixtureEPProvider, OfflineEPProvider
from ep_mcp.models.observation import ScientificParameter, SourceObservation
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "config/scientific_defaults.yaml"


@pytest.fixture
def resolver():
    return MetadataResolver(POLICY)


def test_all_inventory_fields_have_native_locators(resolver):
    fields = json.loads(
        (ROOT / "contracts/ep-source-observation-inventory-v1.2.json").read_text()
    )["fields"]
    payload = dict.fromkeys(fields) | {"future": ["verbatim"]}
    raw = SourceObservation(**payload)
    assert set(fields) <= SourceObservation.model_fields.keys()
    ctx = next(FixtureEPProvider(resolver).list_candidates()).provenance.context
    record = normalize(raw, ctx, resolver)
    assert record.provenance.payload == payload
    assert set(record.provenance.locators.values()) == set(fields)


def test_synthetic_snapshots(resolver):
    provider = FixtureEPProvider(resolver)
    large, missing, artifact, ambiguous, invalid, conflict = provider.list_candidates()
    assert all(x.provenance.context.synthetic for x in provider.list_candidates())
    assert large.identity.obs_id == "00001"
    assert large.photometry.flux == 1e20
    assert large.timing.obs_time.isoformat() == "2000-01-01T00:00:00+00:00"
    assert large.timing.exp_time == 0
    assert (large.activity.frac_flux, large.activity.ratio_flux) == (100, -2)
    assert large.localization.radius_arcsec.value == 210
    assert large.localization.radius_arcsec.assumptions == ()
    assert large.metadata["flux_energy_band_kev"].value == [0.1, 6.0]
    assert missing.photometry.flux is None and not missing.provenance.issues
    assert (
        "flux" in missing.provenance.payload and "ra" not in missing.provenance.payload
    )
    assert missing.metadata["source_id_physical_identity"].value is None
    assert provider.get_candidate("SIM-002") == missing
    assert missing.identity.so_id == "00042"
    assert missing.provenance.payload["so_id"] == "00042"
    assert artifact.classification.classification == "artifact"
    assert ambiguous.classification.type != ambiguous.classification.ai_classification
    assert invalid.localization.ra is None and invalid.photometry.flux is None
    assert set(invalid.provenance.issues) == {
        "photometry.flux",
        "activity.frac_flux",
        "localization.ra",
        "localization.dec",
    }
    assert (
        conflict.localization.radius_arcsec is None
        and "pipeline.instrument" in conflict.provenance.issues
    )
    assert provider.get_candidate("00023") is None
    assert provider.get_candidate("00042") is None


def test_offline_independent_policy_and_serializer(tmp_path):
    config = yaml.safe_load(POLICY.read_text())
    config["inferred"]["WXT"]["pos_err_containment_probability"] = 0.8
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(config))
    resolver = MetadataResolver(path)
    ctx = next(
        FixtureEPProvider(resolver).list_candidates()
    ).provenance.context.model_dump(mode="json")
    ctx["serializer"] = "NotebookQuickToolSO"
    raw = {
        "id": 4,
        "pos_err": 2,
        "obs_time": "2001-01-01T01:02:03",
        "flux": "-1.2",
        "ra": 15,
    }
    snapshot = tmp_path / "export.json"
    snapshot.write_text(json.dumps({"context": ctx, "records": [raw]}))
    row = OfflineEPProvider(snapshot, resolver).get_candidate("4")
    assert row.identity.id == "4" and row.localization.ra is None
    assert row.timing.obs_time.utcoffset().total_seconds() == 0
    assert row.photometry.flux == -1.2
    assert row.metadata["pos_err_containment_probability"].value == 0.8
    assert (
        row.localization.radius_arcsec.value == 210
        and not row.localization.radius_arcsec.assumptions
    )
    assert row.localization.reported_radius_arcsec.value == 2
    measured = MeasurementMetadata(
        evidence="test measurement",
        native_pos_err_unit="arcmin",
        flux_energy_band_kev=(1, 3),
    )
    conflict = normalize(
        SourceObservation(**raw), row.provenance.context, resolver, measured
    )
    assert conflict.localization.radius_arcsec.value == 210
    assert conflict.localization.reported_radius_arcsec is None
    assert "metadata.native_pos_err_unit" in conflict.provenance.issues
    assert conflict.metadata["flux_energy_band_kev"].status == "confirmed"
    assert conflict.metadata["flux_energy_band_kev"].value == [1, 3]
    with pytest.raises(ValidationError):
        ScientificParameter(value=1, status="unknown", evidence="test")


@pytest.mark.parametrize(
    "serializer,instrument,raw_error,unit,reported,analysis",
    [
        ("native", "WXT", 3.5, "arcmin", 210, 210),
        ("native", "WXT", "1.500", "arcmin", 90, 210),
        ("NotebookQuickToolSO", "WXT", 210, "arcsec", 210, 210),
        ("NotebookQuickToolSO", "WXT", 90, "arcsec", 90, 210),
        ("native", "WXT", 0, "arcmin", 0, 210),
        ("unknown", "WXT", 3.5, None, None, 210),
        ("NotebookQuickToolSO", "SY01", 90, "arcsec", 90, 90),
        ("native", "SY01", 3.5, None, None, None),
    ],
)
def test_reported_error_conversion_is_separate_from_wxt_default(
    resolver, serializer, instrument, raw_error, unit, reported, analysis
):
    ctx = FixtureEPProvider(resolver).context.model_copy(
        update={"serializer": serializer, "instrument": instrument}
    )
    row = normalize(SourceObservation(pos_err=raw_error), ctx, resolver)
    assert row.provenance.payload["pos_err"] == raw_error
    assert type(row.provenance.payload["pos_err"]) is type(raw_error)
    assert row.metadata["native_pos_err_unit"].value == unit
    assert row.localization.pos_err == float(raw_error)
    observed = row.localization.reported_radius_arcsec
    radius = row.localization.radius_arcsec
    assert (observed.value if observed else None) == reported
    assert (radius.value if radius else None) == analysis
    if observed:
        assert observed.status == "derived"
        assert observed.inputs == (
            "localization.pos_err",
            "metadata.native_pos_err_unit",
        )
    if instrument == "WXT":
        assert radius.status == "policy_default" and "scientific_defaults.yaml v4" in radius.evidence
        assert radius.inputs == ("metadata.adopted_radius_arcsec",)
        assert not radius.assumptions
        assert row.metadata["pos_err_containment_probability"].status == "inferred"
        assert (
            "scientific_defaults.yaml v4"
            in row.metadata["pos_err_containment_probability"].evidence
        )


def test_wxt_default_supplies_no_containment(tmp_path):
    config = yaml.safe_load(POLICY.read_text())
    del config["inferred"]["WXT"]["pos_err_containment_probability"]
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(config))
    resolver = MetadataResolver(path)
    row = FixtureEPProvider(resolver).get_candidate("SIM-001")
    assert row.localization.radius_arcsec.value == 210
    assert row.metadata["pos_err_containment_probability"].status == "unknown"
    assert row.metadata["pos_err_containment_probability"].value is None


def test_serialized_candidate_matrix(tmp_path, resolver):
    """Exercise native export ingestion, including repeated identities."""
    from ep_mcp.models.observation import Observation

    ctx = next(FixtureEPProvider(resolver).list_candidates()).provenance.context
    valid = dict(
        id="SIM-A",
        source_id="shared",
        ra=12,
        dec=-6,
        pos_err=2,
        flux="1.2300e-12",
        frac_flux=0,
        ai_params={},
        future={"items": []},
        obs_time="2001-01-01T01:00:00+01:00",
    )
    records = [
        valid,
        valid,
        valid | {"flux": "0"},
        dict(id="SIM-B", source_id="shared", ra=15, dec=8),
        dict(id="bad-ra", ra=-1, dec=0),
        dict(id="bad-dec", ra=0, dec=91),
        dict(id="low", frac_flux=-1),
        dict(id="high", frac_flux=101),
    ]
    path = tmp_path / "synthetic.json"
    path.write_text(
        json.dumps(dict(context=ctx.model_dump(mode="json"), records=records))
    )
    provider = OfflineEPProvider(path, resolver)
    rows = []
    for record in provider.list_candidates():
        encoded = record.model_dump_json()
        assert Observation.model_validate_json(encoded) == record
        rows.append(json.loads(encoded))
    assert [row["provenance"]["payload"] for row in rows] == records
    first, duplicate, revision, other, *invalid = rows
    assert first["provenance"]["issues"] == {}
    assert first == duplicate
    assert first["provenance"]["evidence_id"] != revision["provenance"]["evidence_id"]
    with pytest.raises(ValueError, match="ambiguous detection ID"):
        provider.get_candidate("SIM-A")
    assert [r["localization"]["ra"] for r in (first, other)] == [12, 15]
    assert first["identity"]["source_id"] == other["identity"]["source_id"]
    assert first["photometry"]["flux"] == 1.23e-12
    assert other["photometry"]["flux"] is None
    assert other["localization"]["pos_err"] is None
    assert other["localization"]["radius_arcsec"]["value"] == 210
    assert first["pipeline"]["ai_params"] == {}
    assert first["timing"]["obs_time"] == "2001-01-01T00:00:00Z"
    expected = {
        "coordinate_reference": ("equatorial J2000", "policy_default"),
        "ra_unit": ("deg", "policy_default"),
        "dec_unit": ("deg", "policy_default"),
        "observation_time_scale": ("UTC", "policy_default"),
        "flux_unit": ("erg cm^-2 s^-1", "policy_default"),
        "frac_flux": (
            {"meaning": "historical flux percentile ranking", "range": [0, 100]},
            "policy_default",
        ),
        "native_pos_err_unit": ("arcmin", "policy_default"),
        "pos_err_containment_probability": (0.9, "inferred"),
        "flux_energy_band_kev": ([0.1, 6.0], "inferred"),
        "flux_absorption": (None, "unknown"),
    }
    for key, (value, status) in expected.items():
        assert first["metadata"][key]["value"] == value
        assert first["metadata"][key]["status"] == status
    assert first["localization"]["radius_arcsec"]["value"] == 210
    assert all(r["provenance"]["quarantined"] for r in invalid)
    assert not any(r["provenance"]["quarantined"] for r in rows[:4])

    measured = MeasurementMetadata(
        evidence="synthetic measurement note",
        native_pos_err_unit="arcsec",
        pos_err_containment_probability=0.68,
        flux_energy_band_kev=(0.5, 4.0),
    )
    explicit = normalize(SourceObservation(**valid), ctx, resolver, measured)
    obj = json.loads(explicit.model_dump_json())
    assert obj["localization"]["radius_arcsec"]["value"] == 210
    assert obj["localization"]["reported_radius_arcsec"]["value"] == 2
    declared = measured.model_dump(mode="json")
    for key in ("native_pos_err_unit", "pos_err_containment_probability", "flux_energy_band_kev"):
        assert obj["metadata"][key]["status"] == "confirmed"
        assert obj["metadata"][key]["value"] == declared[key]
        assert obj["metadata"][key]["evidence"] == measured.evidence
        assert "overrides" in obj["provenance"]["issues"]["metadata." + key]
    assert not obj["provenance"]["quarantined"]


def test_offline_boundary_export(resolver):
    snapshot = ROOT / "tests/fixtures/synthetic_boundary_export.json"
    provider = OfflineEPProvider(snapshot, resolver)
    rows = list(provider.list_candidates())
    assert [row.identity.id for row in rows] == [
        "SIM-EDGE-01", "SIM-EDGE-02", "SIM-EDGE-03", "SIM-EDGE-04", "SIM-EDGE-05"
    ]
    for row in rows:
        assert row.provenance.context.synthetic
        for key, expected in {
            "flux_statistic": "mean", "flux_absorption": "absorbed",
            "physical_duration": 12, "flux_energy_band_kev": [1, 3],
        }.items():
            parameter = row.metadata[key]
            assert (parameter.value, parameter.status) == (expected, "confirmed")
            assert parameter.evidence == "Invented common metadata for synthetic-boundaries-v1"
        assert provider.get_candidate(row.identity.id) == row
    south, north, missing, omitted, invalid = rows
    assert (south.localization.ra, south.localization.dec) == (0, -90)
    assert (north.localization.ra, north.localization.dec) == (359.999, 90)
    assert (south.photometry.flux, south.activity.frac_flux) == (0, 0)
    assert (north.photometry.flux, north.activity.frac_flux) == (2.4e-12, 100)
    assert south.identity.source_id == north.identity.source_id == "SIM-GROUP"
    assert provider.get_candidate("SIM-GROUP") is None
    assert missing.photometry.flux is None and omitted.photometry.flux is None
    assert missing.provenance.payload["flux"] is None
    assert "flux" not in omitted.provenance.payload
    assert invalid.photometry.flux is None and invalid.localization.ra is None
    assert set(invalid.provenance.issues) == {
        "photometry.flux", "localization.ra", "metadata.flux_energy_band_kev"
    }
