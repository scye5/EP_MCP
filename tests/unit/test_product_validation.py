"""M6.1.2–M6.1.3 scope, schema and anonymous transport regressions."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator

from ep_mcp.adapters.ep_public import PublicEPProductProbe
from ep_mcp.models.observation import SourceContext, SourceObservation, TableLocation
from ep_mcp.models.product_validation import CrossProductValidation
from ep_mcp.services.ep_products import QUICK_LOOK_PATH, TA_JSON_PATH, TDIC_ORIGIN
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize
from ep_mcp.services.product_validation import (
    probe_ep_product_availability,
    validate_ep_products,
)

OBS_ID = "02000000001"
IMAGE = f"{QUICK_LOOK_PATH}/image/{OBS_ID}/CMOS1/v1"
CURVE = f"{QUICK_LOOK_PATH}/lc/{OBS_ID}/CMOS1/3/v1"
SPECTRUM = f"{QUICK_LOOK_PATH}/spectrum/{OBS_ID}/CMOS1/3/v1"
TA = TA_JSON_PATH.format(id="501")
REVIEW_PAGE = "/ep/data_center/ta_records/501"
ROW = {
    "id": 101,
    "source_id": "023",
    "so_id": 501,
    "obs_id": OBS_ID,
    "detnam": "CMOS01",
    "version": "v1",
    "index_in_det": 3,
    "image_url": TDIC_ORIGIN + IMAGE,
    "light_curve_url": CURVE,
    "spectrum_url": TDIC_ORIGIN + SPECTRUM,
    "ta_records_url": TA,
}
CONTEXT = SourceContext(
    origin="synthetic product validation fixture",
    release="synthetic",
    serializer="native",
    retrieved_at=datetime(2000, 1, 1, tzinfo=UTC),
    instrument="WXT",
    synthetic=True,
)
RESOLVER = MetadataResolver(
    Path(__file__).resolve().parents[2] / "config/scientific_defaults.yaml"
)
REVIEW = {
    "candidate_id": 101,
    "so_id": 501,
    "source_id": "023",
    "obs_id": OBS_ID,
    "detnam": "CMOS1",
    "version": "v1",
    "records": [
        {
            "id": 901,
            "src_id": "023",
            "ta_id": 55,
            "classification": "synthetic",
            "comments": None,
            "ta": {"id": 55, "email": "synthetic@example.invalid"},
        }
    ],
    "provenance": {
        "evidence_id": "synthetic-ta",
        "provider": "synthetic EP",
        "record_id": "501",
        "source_url": TDIC_ORIGIN + TA,
        "retrieved_at": "2000-01-01T00:00:00Z",
        "field_locator": "/",
        "extraction_method": "synthetic independent TA capture",
    },
    "synthetic": True,
}


def candidate(**changes):
    return normalize(SourceObservation.model_validate(ROW | changes), CONTEXT, RESOLVER)


def test_preserves_original_urls_scope_and_provenance_without_credentials(monkeypatch):
    monkeypatch.delenv("EP_TDIC_TOKEN", raising=False)
    report = validate_ep_products(candidate(records=REVIEW_PAGE), ta_history=REVIEW)
    assert report.consistency == "consistent"
    assert report.scope.so_id == 501 and report.scope.candidate_id == "101"
    assert (
        report.ta_history.schema_status == "valid"
        and report.ta_history.record_count == 1
    )
    for field, product in report.products.items():
        assert product.original_url == ROW[field]
        assert product.reference.url == ROW[field]
        assert product.reference.provenance.evidence_id == report.provenance.evidence_id
        assert (
            product.reference.source_id == "023"
            and product.reference.candidate_id == 101
        )
        assert product.url_status == "valid" and product.reference_origin == "provided"
        assert product.availability.status == "not_checked"
    assert report.products["image_url"].link_scope.index_in_det is None
    assert report.products["spectrum_url"].link_scope.index_in_det == 3
    assert report.products["ta_records_url"].link_scope.version is None
    encoded = report.model_dump_json()
    assert "synthetic@example.invalid" not in encoded
    assert CrossProductValidation.model_validate_json(encoded) == report
    Draft202012Validator(CrossProductValidation.model_json_schema()).validate(
        json.loads(encoded)
    )


def test_missing_optional_products_and_unavailable_scope():
    report = validate_ep_products(
        candidate(light_curve_url=None, spectrum_url="", ta_records_url=None)
    )
    assert report.consistency == "consistent"
    assert all(
        report.products[key].url_status == "missing"
        for key in ("light_curve_url", "spectrum_url", "ta_records_url")
    )
    assert report.ta_history.schema_status == "not_supplied"
    typed_missing = validate_ep_products(
        candidate(light_curve_url={"field": "light_curve_url", "url": None})
    )
    assert typed_missing.products["light_curve_url"].url_status == "missing"
    assert typed_missing.consistency == "consistent"
    empty = validate_ep_products(
        candidate(
            image_url=None, light_curve_url=None, spectrum_url=None, ta_records_url=None
        )
    )
    assert empty.consistency == "insufficient_information"
    partial = validate_ep_products(candidate(index_in_det=None))
    assert partial.consistency == "insufficient_information"
    assert partial.products["spectrum_url"].consistency == "insufficient_information"


@pytest.mark.parametrize(
    "invalid_url",
    [
        "http://ep.bao.ac.cn" + IMAGE,
        "https://ep.bao.ac.cn.attacker.invalid" + IMAGE,
        "https://ep.bao.ac.cn@attacker.invalid" + IMAGE,
        "//ep.bao.ac.cn" + IMAGE,
        "https://ep.bao.ac.cn:444" + IMAGE,
        "https://ep.bao.ac.cn" + IMAGE + "?token=synthetic",
        IMAGE + "#fragment",
        IMAGE.replace("CMOS1", "%43MOS1"),
        IMAGE.replace("/image/", "/image/../image/"),
        CURVE,
        "/ep/api/science/products/synthetic/content",
        "javascript:alert(1)",
    ],
)
def test_unsafe_or_unrecognized_urls_are_preserved_but_never_probed(invalid_url):
    report = validate_ep_products(
        candidate(
            image_url=invalid_url,
            light_curve_url=None,
            spectrum_url=None,
            ta_records_url=None,
        )
    )
    image = report.products["image_url"]
    assert image.original_url == invalid_url
    assert image.url_status == "invalid" and report.consistency == "inconsistent"

    def deny(_):
        pytest.fail("an invalid reference must never cause an HTTP request")

    checked = asyncio.run(
        probe_ep_product_availability(report, transport=httpx.MockTransport(deny))
    )
    assert checked.products["image_url"].availability.status == "not_checked"


@pytest.mark.parametrize(
    ("field", "url", "key"),
    [
        ("image_url", IMAGE.replace(OBS_ID, "02000000002"), "obs_id"),
        ("light_curve_url", CURVE.replace("/CMOS1/", "/CMOS2/"), "detnam"),
        ("spectrum_url", SPECTRUM.replace("/v1", "/v2"), "version"),
        ("light_curve_url", CURVE.replace("/3/", "/4/"), "index_in_det"),
        ("ta_records_url", TA.replace("501", "101"), "so_id"),
    ],
)
def test_valid_urls_with_conflicting_identifiers(field, url, key):
    report = validate_ep_products(candidate(**{field: url}))
    assert report.consistency == "inconsistent"
    item = report.products[field]
    assert item.url_status == "valid" and item.consistency == "inconsistent"
    assert any(key in finding for finding in item.findings)


def test_cross_product_scope_holds_even_when_snapshot_version_is_missing():
    report = validate_ep_products(
        candidate(version=None, spectrum_url=SPECTRUM.replace("/v1", "/v2"))
    )
    assert report.consistency == "inconsistent"
    assert "Product references disagree on version." in report.findings
    report = validate_ep_products(
        candidate(version=None), ta_history=REVIEW | {"version": "v2"}
    )
    assert report.consistency == "inconsistent"
    assert "Product references and TA capture disagree on version." in report.findings


def test_scoped_product_metadata_and_workbook_id_padding():
    changed = {
        "field": "image_url",
        "url": IMAGE,
        "candidate_id": 23,
        "source_id": "024",
    }
    item = validate_ep_products(candidate(image_url=changed)).products["image_url"]
    assert item.declared_scope.candidate_id == 23
    assert (
        "Original product metadata disagrees with the snapshot candidate_id."
        in item.findings
    )
    assert (
        "Original product metadata disagrees with the snapshot source_id."
        in item.findings
    )
    workbook = candidate(obs_id=int(OBS_ID))
    assert validate_ep_products(workbook).consistency == "inconsistent"
    workbook.provenance.table = TableLocation(
        filename="synthetic.xlsx", file_sha256="a" * 64, sheet="Sheet1", row=2
    )
    assert validate_ep_products(workbook).consistency == "consistent"
    assert workbook.identity.obs_id == str(int(OBS_ID))


def test_original_ta_url_takes_precedence_and_invalid_original_is_not_replaced():
    derived = validate_ep_products(candidate(ta_records_url=None, records=REVIEW_PAGE))
    result = derived.products["ta_records_url"]
    assert result.reference_origin == "derived" and result.original_url == REVIEW_PAGE
    assert result.reference.url == TDIC_ORIGIN + TA
    explicit = validate_ep_products(
        candidate(ta_records_url="javascript:bad", records=REVIEW_PAGE)
    )
    result = explicit.products["ta_records_url"]
    assert result.reference.url is None and result.original_url == "javascript:bad"
    assert result.url_status == "invalid"
    disagree = validate_ep_products(
        candidate(records=REVIEW_PAGE.replace("501", "502"))
    )
    assert disagree.products["ta_records_url"].reference.url == TA
    assert disagree.products["ta_records_url"].consistency == "inconsistent"


def test_native_so_page_and_serializer_evidence_are_distinct():
    row = candidate(
        so_id=None, url=TDIC_ORIGIN + "/ep/data_center/wxt_source_candidate/501/"
    )
    assert validate_ep_products(row).scope.so_id == "501"
    report = validate_ep_products(candidate(so_id=None, url=None))
    assert report.products["ta_records_url"].consistency == "insufficient_information"
    assert report.scope.so_id is None


@pytest.mark.parametrize(
    "data",
    [
        {"records": {"id": 901}},
        {"records": [{"id": True}]},
        {"records": [{"ref_flux": "NaN", "ta": []}]},
        {"records": [{"id": 901, "ta": {"id": False, "email": 7}}]},
    ],
)
def test_malformed_ta_data_returns_schema_failure(data):
    report = validate_ep_products(candidate(), ta_history=REVIEW | data)
    assert report.ta_history.schema_status == "invalid"
    assert report.consistency == "inconsistent"


@pytest.mark.parametrize(
    "data",
    [
        {"candidate_id": 501},
        {"so_id": 101},
        {"source_id": "024"},
        {"obs_id": "02000000002"},
        {"detnam": "CMOS2"},
        {"version": "v2"},
        {"records": [{"id": 901}, {"id": "901"}]},
        {"records": [{"id": 901, "ta_id": 55, "ta": {"id": 54}}]},
    ],
)
def test_ta_relationship_conflicts_are_distinct_from_schema_failure(data):
    report = validate_ep_products(candidate(), ta_history=REVIEW | data)
    assert report.ta_history.schema_status == "valid"
    assert report.ta_history.consistency == report.consistency == "inconsistent"


def test_ta_prior_association_and_empty_history_have_distinct_meanings():
    historic = validate_ep_products(
        candidate(), ta_history=REVIEW | {"records": [{"id": 901, "src_id": "024"}]}
    )
    assert historic.ta_history.schema_status == "valid"
    assert historic.ta_history.consistency == "insufficient_information"
    empty = validate_ep_products(candidate(), ta_history=REVIEW | {"records": []})
    assert (
        empty.ta_history.schema_status == "valid" and empty.ta_history.record_count == 0
    )
    assert empty.consistency == "consistent"


class UnreadableBody(httpx.AsyncByteStream):
    async def __aiter__(self):
        pytest.fail("availability checks must never read the response body")
        yield b""  # pragma: no cover


def test_public_probe_uses_only_head_and_never_sends_cookies(monkeypatch):
    monkeypatch.setenv("EP_TDIC_TOKEN", "synthetic-unused-token")
    seen = []

    def public(request):
        assert request.method == "HEAD"
        assert request.url.host == "ep.bao.ac.cn"
        assert set(request.headers).isdisjoint(
            {"cookie", "authorization", "tdic-token"}
        )
        seen.append(request.url.path)
        return httpx.Response(
            200,
            stream=UnreadableBody(),
            headers={
                "Content-Type": "application/json"
                if request.url.path == TA
                else "image/gif",
                "Set-Cookie": "session=synthetic; Path=/",
            },
        )

    report = validate_ep_products(candidate())
    checked = asyncio.run(
        probe_ep_product_availability(report, transport=httpx.MockTransport(public))
    )
    assert seen == [IMAGE, CURVE, SPECTRUM, TA]
    assert checked.consistency == report.consistency == "consistent"
    assert all(
        item.availability.status == "available" and item.availability.synthetic
        for item in checked.products.values()
    )
    assert all(
        item.availability.status == "not_checked" for item in report.products.values()
    )
    assert checked.ta_history.schema_status == "not_supplied"


@pytest.mark.parametrize(
    ("code", "media", "expected"),
    [
        (401, "text/html", "inaccessible"),
        (403, "application/json", "inaccessible"),
        (404, "application/json", "not_found_or_inaccessible"),
        (302, "text/html", "redirected"),
        (304, "text/html", "unavailable"),
        (405, "text/html", "head_unsupported"),
        (429, "text/html", "rate_limited"),
        (503, "text/html", "unavailable"),
        (200, "text/html", "unexpected_media_type"),
        (200, "application/fits", "unexpected_media_type"),
    ],
)
def test_availability_failures_are_explicit_and_never_retried(code, media, expected):
    seen = []

    def public(request):
        seen.append(request.method)
        return httpx.Response(
            code,
            headers={
                "Location": "https://attacker.invalid/private",
                "Content-Type": media,
            },
            stream=UnreadableBody(),
        )

    async def run():
        async with PublicEPProductProbe(transport=httpx.MockTransport(public)) as probe:
            result = await probe.check("image_url", IMAGE)
            assert result.status == expected and result.http_status == code
            assert result.checked_at is not None

    asyncio.run(run())
    assert seen == ["HEAD"]


def test_availability_timeout_and_unscoped_products_do_not_fail_local_checks():
    def timeout(request):
        assert request.method == "HEAD" and request.url.path == IMAGE
        raise httpx.ReadTimeout("synthetic timeout", request=request)

    report = validate_ep_products(
        candidate(light_curve_url=None, spectrum_url=None, ta_records_url=None)
    )
    checked = asyncio.run(
        probe_ep_product_availability(report, transport=httpx.MockTransport(timeout))
    )
    assert checked.products["image_url"].availability.status == "timeout"
    assert checked.consistency == "consistent"
