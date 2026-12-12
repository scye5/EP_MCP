"""Combined findings retain original uncertainty, access evidence and replay bytes."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator

from ep_mcp.models.measurement_report import EPMeasurementValidationReport
from ep_mcp.models.observation import SourceContext, SourceObservation
from ep_mcp.services.assessment import CandidateDossier
from ep_mcp.services.measurement_report import validate_ep_measurements
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2000, 1, 1, tzinfo=UTC)
CONTEXT = SourceContext(
    origin="synthetic validation report fixture",
    release="synthetic",
    serializer="native",
    retrieved_at=NOW,
    synthetic=True,
    instrument="WXT",
)
PREFIX = "/ep/data_center/obsevation_data/quick_look"
IMAGE = f"{PREFIX}/image/02000000001/CMOS1/v1"
CURVE = f"{PREFIX}/lc/02000000001/CMOS1/3/v1"
SPECTRUM = f"{PREFIX}/spectrum/02000000001/CMOS1/3/v1"
TA = "/ep/api/datacenter/so/501/ta_records"
ROW = {
    "id": 101,
    "so_id": 501,
    "source_id": 99,
    "obs_id": "02000000001",
    "detnam": "CMOS1",
    "version": "v1",
    "index_in_det": 3,
    "pos_err": "3.5",
    "ra": 1,
    "dec": 2,
    "image_url": IMAGE,
    "light_curve_url": CURVE,
    "spectrum_url": SPECTRUM,
    "ta_records_url": TA,
}
HISTORY = {
    "candidate_id": 101,
    "so_id": 501,
    "source_id": 99,
    "records": [
        {
            "id": 7,
            "src_id": 99,
            "ta_id": 8,
            "ta": {"id": 8, "email": "synthetic@example.invalid"},
        }
    ],
    "provenance": {
        "evidence_id": "synthetic-ta",
        "provider": "synthetic TDIC",
        "record_id": "501",
        "retrieved_at": NOW.isoformat(),
        "source_url": TA,
        "field_locator": "/",
        "extraction_method": "synthetic TA capture",
    },
    "synthetic": True,
}
RESOLVER = MetadataResolver(ROOT / "config/scientific_defaults.yaml")


def observation(**changes):
    return normalize(SourceObservation.model_validate(ROW | changes), CONTEXT, RESOLVER)


def test_report_from_saved_dossier_keeps_provenance_and_policy_assumptions():
    dossier = CandidateDossier.model_validate_json(
        (ROOT / "docs/examples/sim-001-dossier.json").read_bytes()
    )
    before = dossier.canonical_json()
    report = asyncio.run(validate_ep_measurements(dossier.association.observation))
    assert dossier.canonical_json() == before
    assert report.candidate_source == "supplied" and report.synthetic is True
    observed = report.metadata.provenance
    assert observed == dossier.association.observation.provenance
    assert observed.payload["id"] == "SIM-001"
    band = report.metadata.checks["metadata.flux_energy_band_kev"]
    assert band.inferred_value == [0.1, 6.0] and band.value is None
    assert band.assumptions == ("flux_energy_band_kev",)
    for field in (
        "coordinate_epoch",
        "flux_statistic",
        "flux_absorption",
        "physical_duration",
        "pos_err_confidence_definition",
    ):
        assert (
            report.findings[f"metadata_fields.metadata.{field}"].status == "unresolved"
        )
    assert report.outcome == "partial"
    assert "product_manifest" not in json.loads(report.canonical_json())
    Draft202012Validator(EPMeasurementValidationReport.model_json_schema()).validate(
        json.loads(report.canonical_json())
    )


def test_anonymous_availability_does_not_certify_numerical_measurements():
    def headers(request):
        assert request.method == "HEAD"
        assert request.headers.get("tdic-token") is None
        if request.url.path == IMAGE:
            return httpx.Response(403)
        if request.url.path == CURVE:
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/json"
                if request.url.path == TA
                else "image/gif"
            },
        )

    report = asyncio.run(
        validate_ep_measurements(
            observation(),
            ta_history=HISTORY,
            check_availability=True,
            transport=httpx.MockTransport(headers),
        )
    )
    findings = report.findings
    assert report.anonymous_availability_requested
    assert findings["availability.image_url"].status == "inaccessible"
    assert findings["availability.light_curve_url"].status == "unresolved"
    assert findings["availability.spectrum_url"].status == "validated"
    assert findings["references.image_url"].status == "validated"
    assert findings["cross_product_consistency"].status == "validated"
    assert findings["visual_quick_look_review"].status == "skipped"
    assert findings["numerical_spectrum"].status == "skipped"
    assert findings["ta_history"].status == "validated"
    assert report.cross_product.ta_history.provenance.evidence_id == "synthetic-ta"
    assert report.cross_product.products["image_url"].availability.http_status == 403
    assert "synthetic@example.invalid" not in report.canonical_json()
    replay = EPMeasurementValidationReport.model_validate_json(report.canonical_json())
    assert replay.sha256() == report.sha256()
    assert report.outcome == "partial"


def test_conflicting_scope_and_invalid_metadata_are_distinct_from_missing_input():
    report = asyncio.run(
        validate_ep_measurements(
            observation(
                ra=360, light_curve_url=CURVE.replace("v1", "v2"), spectrum_url=None
            )
        )
    )
    findings = report.findings
    assert report.outcome == "inconsistent"
    assert findings["metadata_fields.localization.ra"].status == "inconsistent"
    assert findings["references.light_curve_url"].status == "inconsistent"
    assert findings["references.spectrum_url"].status == "skipped"
    assert report.metadata.checks["localization.reported_radius_arcsec"].inputs == (
        "localization.pos_err",
        "metadata.native_pos_err_unit",
    )
