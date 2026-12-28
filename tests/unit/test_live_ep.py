"""Synthetic contract tests for the authenticated TDIC client."""

import asyncio
import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from astropy.io import fits
from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl, SecretStr, ValidationError

from ep_mcp.adapters.ep import (
    AmbiguousCandidateID,
    EPProvider,
    FixtureEPProvider,
    InvalidCandidateID,
)
from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import (
    AUTH_PATH,
    CANDIDATES_PATH,
    ORIGIN,
    PRODUCT_PATH as DETAILS_PATH,
    PRODUCTS_PATH,
    VERSIONS_PATH,
    LiveEPError,
    LiveEPProvider,
)
from ep_mcp.config import parse_config
from ep_mcp.models.archive import Cone, EquatorialPosition
from ep_mcp.models.ep_api import CandidateQuery, LightCurveQuery, ScienceProductQuery
from ep_mcp.models.observation import Observation
from ep_mcp.services.assessment import CandidateDossier
from ep_mcp.services.ep_products import TA_JSON_PATH
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.server import open_server

ROOT = Path(__file__).resolve().parents[2]
START = datetime(1999, 12, 31, 23, tzinfo=UTC)
END = datetime(2000, 1, 1, 1, tzinfo=UTC)
QUERY = CandidateQuery(start=START, end=END)
OBS_ID = "02000000001"
TOKEN = "synthetic-tdic-secret"
AUTH = {"authenticated": True, "user": {"id": 1, "permissions": ["WXT_ACCESS"]}}
ROW = {
    "id": 101,
    "source_id": 23,
    "obs_id": OBS_ID,
    "detnam": "CMOS01",
    "version": "01",
    "instrument": "WXT",
    "ra": 2,
    "dec": -4,
    "pos_err": 90,
    "flux": "1e+20",
    "frac_flux": 100,
    "ratio_flux": -2,
    "obs_time": "2000-01-01T00:00:00",
    "exp_time": 0,
    "lc_url": "/synthetic-lc",
    "light_curve_url": "/synthetic-other-lc",
    "extra_native": {"synthetic": True},
}
PRODUCT_QUERY = LightCurveQuery(
    instrument="WXT",
    obs_id=OBS_ID,
    detnam="CMOS01",
    version="01",
    page_size=1,
)
PRODUCT_PATH = PRODUCTS_PATH.format(instrument="WXT", obs_id=OBS_ID)


def resolver():
    return MetadataResolver(ROOT / "config/scientific_defaults.yaml")


def provider(handler, *, query=QUERY, retry=0, timeout=2, measurement_metadata=None):
    return LiveEPProvider(
        resolver(),
        query,
        SecretStr(TOKEN),
        policy=HttpPolicy(
            interval_seconds=0,
            retries=retry,
            backoff_seconds=0.001,
            total_seconds=timeout,
        ),
        transport=httpx.MockTransport(handler),
        synthetic=True,
        measurement_metadata=measurement_metadata,
    )


def candidates(rows):
    def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        assert request.url.path == CANDIDATES_PATH
        return httpx.Response(200, json=rows)

    return handle


def test_mcp_discovery_preserves_declared_quick_tool_fields(monkeypatch):
    row = ROW | {
        "so_id": "separate-so-key",
        "significance": None,
        "classification": "Star",
        "url": "/ep/synthetic-candidate",
    }
    monkeypatch.setattr(
        "ep_mcp.server.LiveEPProvider",
        lambda resolver, query, token, **kwargs: provider(candidates([row]), query=query),
    )
    contract = json.loads((ROOT / "contracts/ep-openapi.json").read_bytes())
    fields = contract["components"]["schemas"]["NotebookQuickToolSO"]["properties"]

    async def run():
        async with (
            open_server(
                parse_config(["--ep-candidate-discovery-live"]),
                credential=EPCredential(SecretStr(TOKEN)),
            ) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await client.call_tool(
                "list_ep_transient_candidates", QUERY.model_dump(mode="json")
            )
            body = reply.structuredContent
            assert body is not None and body["status"] == "ok" and body["synthetic"]
            (item,) = body["result"]["items"]
            assert item["identity"]["so_id"] == row["so_id"]
            assert item["quick_tool_fields"] == {key: row[key] for key in fields if key in row}

    asyncio.run(run())


def test_snapshot_normalizes_through_provider_interface():
    observed = []
    query = CandidateQuery(
        start=START.astimezone(timezone(timedelta(hours=8))),
        end=END.astimezone(timezone(timedelta(hours=8))),
        cone=Cone(
            center=EquatorialPosition(ra_deg=2, dec_deg=-4, frame="FK5_J2000"),
            radius=60,
            unit="arcmin",
        ),
    )

    def handle(request):
        assert request.url.host == "ep.bao.ac.cn" and request.url.scheme == "https"
        assert request.method == "GET" and request.headers["tdic-token"] == TOKEN
        assert (
            "cookie" not in request.headers and "authorization" not in request.headers
        )
        observed.append(request)
        if request.url.path == AUTH_PATH:
            return httpx.Response(
                200,
                json=AUTH,
                headers={"Set-Cookie": "ep-tdic-session=should-not-be-used; Path=/"},
            )
        assert dict(request.url.params) == {
            "start_time": "1999-12-31T23:00:00",
            "end_time": "2000-01-01T01:00:00",
            "ra": "2.0",
            "dec": "-4.0",
            "radius": "1.0",
        }
        return httpx.Response(200, json=[ROW])

    async def run():
        async with provider(handle, query=query) as live:
            ep: EPProvider = live
            (row,) = ep.list_candidates()
            fixed = next(FixtureEPProvider(resolver()).list_candidates())
            assert row.identity.id == "101" and row.identity.obs_id == OBS_ID
            assert (
                row.localization.radius_arcsec.value
                == fixed.localization.radius_arcsec.value
                == 210
            )
            assert row.timing == fixed.timing and row.photometry == fixed.photometry
            assert row.activity == fixed.activity
            assert row.metadata["native_pos_err_unit"].status == "confirmed"
            assert row.metadata["native_pos_err_unit"].value == "arcsec"
            for key in ("pos_err_containment_probability", "flux_energy_band_kev"):
                assert (
                    row.metadata[key] == fixed.metadata[key]
                    and row.metadata[key].status == (
                        "confirmed" if key == "pos_err_containment_probability" else "inferred"
                    )
                )
            for key in (
                "flux_statistic",
                "flux_absorption",
                "numerical_light_curve_access",
            ):
                assert (
                    row.metadata[key].value is None
                    and row.metadata[key].status == "unknown"
                )
            assert row.provenance.payload == ROW
            assert (
                row.provenance.context.synthetic
                and row.provenance.context.release == "unreported"
            )
            assert row.provenance.api.field_locator == "/0"
            assert row.provenance.api.source_url.startswith(
                ORIGIN + CANDIDATES_PATH + "?"
            )
            assert (
                row.provenance.api.revision == "01"
                and row.provenance.api.release is None
            )
            assert (
                row.provenance.api.request_sha256 and row.provenance.api.response_sha256
            )
            assert row.products.lc_url.url == "/synthetic-lc"
            assert row.products.light_curve_url.url == "/synthetic-other-lc"
            assert TOKEN not in row.model_dump_json()
            assert ep.get_candidate("101") == Observation.model_validate_json(
                row.model_dump_json()
            )
            row.identity.id = "999"
            assert ep.get_candidate("101") is not None
            assert ep.get_candidate("999") is None
            with pytest.raises(InvalidCandidateID, match="decimal candidate"):
                ep.get_candidate("SIM-001")
        with pytest.raises(RuntimeError, match="provider context"):
            live.list_candidates()

    asyncio.run(run())
    assert [req.url.path for req in observed] == [AUTH_PATH, CANDIDATES_PATH]


def test_candidate_id_is_stable_across_snapshot_retrievals():
    async def run():
        first = ROW | {"so_id": 501}
        refreshed = first | {"version": "02", "so_id": 502, "source_id": 24}
        for payload in (first, refreshed):
            async with provider(candidates([payload])) as live:
                (listed,) = live.list_candidates()
                one = live.get_candidate("101")
                two = live.get_candidate("101")
                assert one == two == listed
                assert one.identity.id == "101"
                assert one.identity.so_id == str(payload["so_id"])
                assert one.identity.source_id == str(payload["source_id"])
                assert one.identity.obs_id == OBS_ID
                assert one.pipeline.version == payload["version"]
                assert one.provenance.payload == payload
                assert type(one.provenance.payload["id"]) is int
                assert one.metadata["candidate_id_persistence"].value is True
                assert (
                    "scientific_defaults.yaml v5"
                    in one.metadata["candidate_id_persistence"].evidence
                )
                for alias in (one.identity.so_id, one.identity.source_id):
                    assert live.get_candidate(alias) is None
                assert {
                    ref.so_id for ref in live.list_so_product_references("101")
                } == {payload["so_id"]}

    asyncio.run(run())


def test_empty_and_missing_fields_and_ambiguous_rows():
    async def run():
        async with provider(candidates([])) as ep:
            assert list(ep.list_candidates()) == [] and ep.get_candidate("101") is None
        rows = [
            {},
            {"id": 101},
            {"id": 101, "instrument": "SY01", "pos_err": 45},
            {
                "id": 100,
                "ra": 361,
                "dec": -90,
                "obs_id": 12,
                "source_id": True,
                "obs_time": START.isoformat(),
                "flux": "broken",
                "frac_flux": -1,
            },
        ]
        async with provider(candidates(rows)) as ep:
            missing, minimal, sy01, bad = ep.list_candidates()
            assert missing.identity.id is None and missing.provenance.quarantined
            assert missing.provenance.payload == {}
            assert minimal.identity.id == "101" and not minimal.provenance.quarantined
            assert minimal.timing.obs_time is None and minimal.photometry.flux is None
            assert sy01.localization.radius_arcsec.value == 45
            assert sy01.metadata["flux_energy_band_kev"].status == "unknown"
            assert sy01.metadata["pos_err_containment_probability"].value is None
            assert bad.provenance.payload == rows[-1]
            assert bad.provenance.quarantined and bad.localization.ra is None
            assert {
                "localization.ra",
                "identity.obs_id",
                "identity.source_id",
                "timing.obs_time",
                "photometry.flux",
                "activity.frac_flux",
            } <= bad.provenance.issues.keys()
            with pytest.raises(AmbiguousCandidateID):
                ep.get_candidate("101")

    asyncio.run(run())


def test_observation_start_boundaries_and_native_so_versions():
    rows = [
        {**ROW, "id": 101, "version": "v2"},
        {**ROW, "id": 102, "version": "v1"},
        {**ROW, "id": 103, "detnam": "CMOS02", "version": "v11"},
        {**ROW, "id": 104, "obs_time": START.isoformat()},
        {**ROW, "id": 105, "obs_time": END.isoformat()},
        {
            **ROW,
            "id": 106,
            "obs_time": (START - timedelta(seconds=1)).isoformat(),
            "exp_time": 900,
        },
    ]

    def handle(request):
        if request.url.path == CANDIDATES_PATH:
            assert set(request.url.params) == {"start_time", "end_time"}
        return candidates(rows)(request)

    async def run():
        async with provider(handle) as live:
            returned = list(live.list_candidates())
            assert [row.identity.id for row in returned] == [
                str(row["id"]) for row in rows
            ]
            assert {row.identity.source_id for row in returned} == {"23"}
            assert [row.pipeline.version for row in returned] == [
                row["version"] for row in rows
            ]
            assert all(not row.provenance.quarantined for row in returned[:3])
            assert all(
                row.provenance.quarantined
                and "open interval" in row.provenance.issues["timing.obs_time"]
                for row in returned[3:]
            )

    asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "data", "kind"),
    [
        (401, b"", "authentication"),
        (403, b"<html>private account data</html>", "forbidden"),
        (302, b"", "authentication"),
        (200, b'{"authenticated":false}', "authentication"),
        (200, b'{"error":"private account data"}', "authentication"),
        (200, b'{"authenticated":true,"user":[]}', "invalid_response"),
        (200, b"<html>login</html>", "invalid_response"),
    ],
)
def test_auth_failure_stops_before_candidate_request(status, data, kind):
    calls = []

    def handle(request):
        calls.append(request.url.path)
        return httpx.Response(
            status, content=data, headers={"Location": "https://invalid.example/"}
        )

    async def run():
        with pytest.raises(LiveEPError) as err:
            async with provider(handle):
                pytest.fail("the authentication response was accepted")
        assert err.value.kind == kind and "private" not in str(err.value)

    asyncio.run(run())
    assert calls == [AUTH_PATH]


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (b'{"error":"sensitive rejection"}', "rejected"),
        (b'{"data":[],"next_cursor":"opaque"}', "invalid_response"),
        (b'["row"]', "invalid_response"),
        (b'[{"id":1,"ra":NaN}]', "invalid_response"),
        (b'[{"id":1,"ra":1e999}]', "invalid_response"),
        (b"{", "invalid_response"),
    ],
)
def test_candidate_response_errors(response, kind):
    def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        return httpx.Response(200, content=response)

    async def run():
        with pytest.raises(LiveEPError) as err:
            async with provider(handle):
                pytest.fail("the broken candidate response was accepted")
        assert err.value.kind == kind and "sensitive" not in str(err.value)

    asyncio.run(run())


def test_legacy_candidate_error_rechecks_lost_authorization():
    calls = []

    def handle(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=AUTH if len(calls) == 1 else {"error": TOKEN})

    async def run():
        with pytest.raises(LiveEPError) as err:
            async with provider(handle):
                pytest.fail("expired token accepted")
        assert err.value.kind == "revoked" and TOKEN not in str(err.value)

    asyncio.run(run())
    assert calls == [AUTH_PATH, CANDIDATES_PATH, AUTH_PATH]


def test_reflected_token_never_becomes_candidate_data():
    async def run():
        row = {**ROW, "url": f"{ORIGIN}/ep/synthetic?token={TOKEN}"}
        with pytest.raises(LiveEPError, match="credential material") as err:
            async with provider(candidates([row])):
                pytest.fail("credential leaked into the snapshot")
        assert TOKEN not in str(err.value)

    asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "retry_after", "kind", "attempts"),
    [
        (429, "0", None, 2),
        (429, "3600", "rate_limit", 1),
        (503, None, None, 2),
        (400, None, "http", 1),
    ],
)
def test_bounded_retries(status, retry_after, kind, attempts):
    candidate_calls = []

    def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        candidate_calls.append(request.url.path)
        if len(candidate_calls) == 1:
            headers = {"Retry-After": retry_after} if retry_after is not None else {}
            return httpx.Response(status, headers=headers)
        return httpx.Response(200, json=[])

    async def query():
        async with provider(handle, retry=1) as ep:
            assert not list(ep.list_candidates())

    if kind:
        with pytest.raises(LiveEPError) as err:
            asyncio.run(query())
        assert err.value.kind == kind
    else:
        asyncio.run(query())
    assert len(candidate_calls) == attempts


def test_request_timeout():
    async def handle(request):
        if request.url.path == AUTH_PATH:
            return httpx.Response(200, json=AUTH)
        await asyncio.sleep(1)
        return httpx.Response(200, json=[])

    async def run():
        with pytest.raises(LiveEPError) as err:
            async with provider(handle, timeout=0.01):
                pytest.fail("the deadline was ignored")
        assert err.value.kind == "timeout" and err.value.retryable

    asyncio.run(run())


def product_page(cursor=None, **changes):
    payload = {
        "product_id": "synthetic-id",
        "content_url": "/ep/api/science/products/synthetic-id/content",
        "obs_id": OBS_ID,
        "instrument": "WXT",
        "detnam": "CMOS01",
        "version": "01",
        "archive_version": "3bc",
        "level": 3,
        "product_type": "LC",
        "filename": "synthetic.lc",
        "mime_type": "application/fits",
        "size_bytes": 100,
        "checksum": None,
        "extra": {"synthetic": True},
    }
    return {
        "items": [{**payload, **changes}],
        "page": {
            "returned_count": 1,
            "has_more": cursor is not None,
            "next_cursor": cursor,
        },
        "result_complete": cursor is None,
        "access_scope": "authorized",
    }


def test_metadata_versions_and_paginated_light_curves():
    requests = []

    def handle(request):
        path = request.url.path
        requests.append(path)
        if path == VERSIONS_PATH:
            assert dict(request.url.params) == {"obs_id": OBS_ID, "detnam": "1"}
            return httpx.Response(
                200,
                json={
                    "latest_version": "01",
                    "all_versions": {"01": "/synthetic-version"},
                },
            )
        if path == PRODUCT_PATH:
            params = dict(request.url.params)
            cursor = params.pop("cursor", None)
            assert params == {
                "level": "3",
                "detnam": "CMOS01",
                "version": "01",
                "product_type": "LC",
                "page_size": "1",
            }
            if cursor:
                assert cursor == "opaque-page-2"
                return httpx.Response(200, json=product_page(filename="synthetic-2.lc"))
            return httpx.Response(200, json=product_page("opaque-page-2"))
        return candidates([ROW])(request)

    async def run():
        async with provider(handle) as ep:
            versions = await ep.get_observation_versions(OBS_ID, "1")
            assert (
                versions.metadata.latest_version == "01"
                and versions.provenance.record_id == OBS_ID
            )
            with pytest.raises(ValueError, match="current candidate snapshot"):
                await ep.get_observation_versions("99999999999", "CMOS01")
            first = await ep.list_light_curve_products(PRODUCT_QUERY)
            assert not first.metadata.result_complete and first.metadata.page.has_more
            second = await ep.list_light_curve_products(
                PRODUCT_QUERY.model_copy(
                    update={"cursor": first.metadata.page.next_cursor}
                )
            )
            assert second.metadata.result_complete and not second.metadata.page.has_more
            assert second.metadata.items[0].filename == "synthetic-2.lc"
            assert first.metadata.items[0].archive_version == "3bc"
            assert second.metadata.items[0].model_extra == {
                "extra": {"synthetic": True}
            }
            assert "opaque-page-2" not in second.provenance.model_dump_json()

    asyncio.run(run())
    assert requests == [
        AUTH_PATH,
        CANDIDATES_PATH,
        VERSIONS_PATH,
        PRODUCT_PATH,
        PRODUCT_PATH,
    ]


@pytest.mark.parametrize(
    "status, body, kind",
    [
        (409, {}, "stale"),
        (404, {}, "not_found"),
        (200, product_page("same-cursor"), "invalid_response"),
        (200, product_page(obs_id="99999999999"), "invalid_response"),
        (
            200,
            {**product_page("another-cursor"), "result_complete": True},
            "invalid_response",
        ),
    ],
)
def test_product_page_failures(status, body, kind):
    def handle(request):
        if request.url.path == PRODUCT_PATH:
            return httpx.Response(status, json=body)
        return candidates([ROW])(request)

    async def run():
        async with provider(handle) as ep:
            with pytest.raises(LiveEPError) as err:
                await ep.list_light_curve_products(
                    PRODUCT_QUERY.model_copy(update={"cursor": "same-cursor"})
                )
            assert err.value.kind == kind

    asyncio.run(run())


QUICK_LOOK_BASE = "/ep/data_center/obsevation_data/quick_look"
IMAGE_PATH = f"{QUICK_LOOK_BASE}/image/{OBS_ID}/CMOS1/v1"
CURVE_PATH = f"{QUICK_LOOK_BASE}/lc/{OBS_ID}/CMOS1/3/v1"
SPECTRUM_PATH = f"{QUICK_LOOK_BASE}/spectrum/{OBS_ID}/CMOS1/3/v1"
REFERENCE_ROW = {
    **ROW,
    "detnam": "CMOS1",
    "version": "v1",
    "index_in_det": 3,
    "url": ORIGIN + "/ep/data_center/wxt_source_candidate/101/",
    "image_url": ORIGIN + IMAGE_PATH,
    "light_curve_url": ORIGIN + CURVE_PATH,
    "spectrum_url": ORIGIN + SPECTRUM_PATH,
    "records": ORIGIN + "/ep/data_center/ta_records/101",
}
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRfwAAAAASUVORK5CYII="
)


def test_so_reference_normalization_and_missing_fields():
    seen = []
    row = {
        **REFERENCE_ROW,
        "so_id": 501,
        "records": ORIGIN + "/ep/data_center/ta_records/501",
    }

    def handle(request):
        seen.append(request.url.path)
        return candidates([row, {"id": 102, "image_url": None}])(request)

    async def run():
        async with provider(handle) as live:
            by_field = {
                item.field: item for item in live.list_so_product_references("101")
            }
            expected = {
                field: row[field]
                for field in (
                    "url",
                    "image_url",
                    "light_curve_url",
                    "spectrum_url",
                    "records",
                )
            }
            expected["ta_records_url"] = ORIGIN + TA_JSON_PATH.format(id=501)
            assert {field: item.url for field, item in by_field.items()} == expected
            for field, item in by_field.items():
                assert (item.candidate_id, item.so_id, item.source_id) == (101, 501, 23)
                assert (item.obs_id, item.detnam, item.version) == (
                    OBS_ID,
                    "CMOS1",
                    "v1",
                )
                assert item.access_status == "unverified"
                native_field = "records" if field == "ta_records_url" else field
                assert item.provenance.field_locator == f"/0/{native_field}"
                assert item.synthetic
            assert "documented TA JSON route" in (
                by_field["ta_records_url"].provenance.extraction_method
            )
            missing = live.list_so_product_references("102")
            assert all(
                item.access_status == "missing" and item.url is None for item in missing
            )
            assert live.get_candidate("102").provenance.payload == {
                "id": 102,
                "image_url": None,
            }

    asyncio.run(run())
    assert seen == [AUTH_PATH, CANDIDATES_PATH]


def test_reference_versions_and_measurement_band_survive_live_normalization():
    async def run():
        payload = [
            {**REFERENCE_ROW, "source_id": 19},
            {
                **REFERENCE_ROW,
                "source_id": 19,
                "id": 102,
                "records": ORIGIN + "/ep/data_center/ta_records/102",
                "version": "v2",
                "image_url": ORIGIN + IMAGE_PATH.replace("/v1", "/v2"),
            },
        ]
        band = MeasurementMetadata(
            evidence="synthetic dataset metadata", flux_energy_band_kev=(0.1, 5.5)
        )
        async with provider(candidates(payload), measurement_metadata=band) as live:
            first, second = live.list_candidates()
            assert first.products.image_url.version == "v1"
            assert second.products.image_url.version == "v2"
            assert first.products.image_url.obs_id == second.products.image_url.obs_id
            assert first.products.image_url.url != second.products.image_url.url
            assert second.products.spectrum_url.version == "v1"
            assert "products.spectrum_url" in second.provenance.issues
            assert first.metadata["flux_energy_band_kev"].value == [0.1, 5.5]
            assert first.metadata["flux_energy_band_kev"].evidence == band.evidence
            assert first.metadata["flux_statistic"].value is None
            assert first.metadata["flux_absorption"].value is None

    asyncio.run(run())


def test_unverified_reference_is_retained_without_fetching():
    url = "https://elsewhere.invalid" + CURVE_PATH + "?label=synthetic"

    async def run():
        async with provider(
            candidates([{**REFERENCE_ROW, "light_curve_url": url}])
        ) as live:
            row = live.get_candidate("101")
            assert row.products.light_curve_url.url == url
            assert row.products.light_curve_url.access_status == "unverified"

    asyncio.run(run())


def fits_bytes():
    output = BytesIO()
    fits.HDUList([fits.PrimaryHDU(), fits.BinTableHDU(name="RATE")]).writeto(output)
    return output.getvalue()


@pytest.mark.parametrize(
    "product_type, mime, data, expected_format",
    [
        ("LC", "application/fits", fits_bytes(), "FITS"),
        ("IMG", "image/png", PNG, "PNG"),
        ("PHA", "application/octet-stream", fits_bytes(), "FITS"),
    ],
)
def test_authorized_science_metadata_and_controlled_content(
    product_type, mime, data, expected_format
):
    meta_path = DETAILS_PATH.format(product_id="synthetic-id")
    calls = []
    page = product_page(
        product_type=product_type,
        version="v1",
        mime_type=mime,
        size_bytes=len(data),
        checksum=hashlib.md5(data, usedforsecurity=False).hexdigest().upper(),
    )

    def handle(request):
        calls.append(request.url.path)
        assert (
            request.headers["tdic-token"] == TOKEN and "cookie" not in request.headers
        )
        if request.url.path == PRODUCT_PATH:
            assert request.url.params["product_type"] == product_type
            return httpx.Response(200, json=page)
        if request.url.path == meta_path:
            return httpx.Response(200, json=page["items"][0])
        if request.url.path == meta_path + "/content":
            return httpx.Response(200, headers={"Content-Type": mime}, content=data)
        return candidates([REFERENCE_ROW])(request)

    async def run():
        async with provider(handle) as live:
            query = ScienceProductQuery.model_validate(
                {
                    **PRODUCT_QUERY.model_dump(),
                    "version": "v1",
                    "product_type": product_type,
                }
            )
            product = (await live.list_science_products(query)).metadata.items[0]
            metadata = await live.get_science_product_metadata(
                "101", product.product_id
            )
            assert (
                metadata.retrieval_status == "metadata_available"
                and metadata.content_type is None
            )
            assert (
                metadata.metadata == product
                and metadata.metadata.archive_version == "3bc"
            )
            assert metadata.so_id == "101" and metadata.obs_id == OBS_ID
            assert metadata.synthetic and TOKEN not in metadata.model_dump_json()
            assert calls[-1] == meta_path
            content = await live.get_science_product_content("101", product.product_id)
            assert (
                content.data == data and content.record.retrieval_status == "retrieved"
            )
            assert (
                content.record.content_type == mime
                and content.record.file_format == expected_format
            )
            assert (
                content.record.content_provenance.response_sha256
                == hashlib.sha256(data).hexdigest()
            )
            if expected_format == "FITS":
                with fits.open(BytesIO(content.data), memmap=False) as hdus:
                    assert hdus["RATE"] is not None

    asyncio.run(run())
    assert calls == [
        AUTH_PATH,
        CANDIDATES_PATH,
        PRODUCT_PATH,
        meta_path,
        meta_path,
        meta_path + "/content",
    ]


@pytest.mark.parametrize(
    "status, media, data, product_changes, failure",
    [
        (401, "application/json", b"{}", {}, "authentication"),
        (403, "application/json", b"{}", {}, "forbidden"),
        (302, "text/html", b"", {}, "authentication"),
        (404, "application/json", b"{}", {}, "not_found"),
        (409, "application/json", b"{}", {}, "stale"),
        (206, "application/fits", fits_bytes(), {}, "invalid_response"),
        (200, "text/html", b"<html>log in</html>", {}, "invalid_response"),
        (200, "application/fits", fits_bytes(), {"size_bytes": 1}, "invalid_response"),
        (
            200,
            "application/fits",
            fits_bytes(),
            {"checksum": "0" * 32},
            "invalid_response",
        ),
        (200, "application/fits", fits_bytes(), {"size_bytes": 3_000_000}, "oversize"),
    ],
)
def test_controlled_content_failures(status, media, data, product_changes, failure):
    meta_path = DETAILS_PATH.format(product_id="synthetic-id")
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.url.path == meta_path:
            return httpx.Response(
                200, json=product_page(size_bytes=None)["items"][0] | product_changes
            )
        if request.url.path == meta_path + "/content":
            return httpx.Response(
                status,
                headers={"Content-Type": media, "Location": "https://other.invalid/"},
                content=data,
            )
        return candidates([ROW])(request)

    async def run():
        async with provider(handle) as live:
            result = await live.get_science_product_content("101", "synthetic-id")
            assert (
                result.data is None and result.record.retrieval_status == "unavailable"
            )
            assert (
                result.record.failure == failure
                and TOKEN not in result.record.model_dump_json()
            )

    asyncio.run(run())
    assert calls == [AUTH_PATH, CANDIDATES_PATH, meta_path] + (
        [] if failure == "oversize" else [meta_path + "/content"]
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"content_url": "https://other.invalid/file"},
        {"content_url": "/ep/api/science/products/another-id/content"},
        {"product_id": "different-id"},
        {"version": "02"},
        {"obs_id": "99999999999"},
        {"detnam": "CMOS02"},
        {"product_type": "EVT"},
        {"checksum": "unexpected"},
    ],
)
def test_controlled_file_refuses_mismatched_detail(changes):
    meta_path = DETAILS_PATH.format(product_id="synthetic-id")

    def handle(request):
        if request.url.path == meta_path:
            return httpx.Response(200, json=product_page(**changes)["items"][0])
        return candidates([ROW])(request)

    async def run():
        async with provider(handle) as live:
            with pytest.raises(LiveEPError) as err:
                await live.get_science_product_content("101", "synthetic-id")
            assert err.value.kind == "invalid_response"

    asyncio.run(run())


@pytest.mark.parametrize(
    "start, end",
    [
        (START, START),
        (START, datetime(2000, 1, 5, tzinfo=UTC)),
        (START.replace(microsecond=1), END),
        (START.replace(tzinfo=None), END),
    ],
)
def test_rejects_invalid_candidate_windows(start, end):
    with pytest.raises(ValidationError):
        CandidateQuery(start=start, end=end)


def test_no_token_and_no_raw_product_selectors():
    with pytest.raises(LiveEPError, match="EP_TDIC_TOKEN"):
        LiveEPProvider(resolver(), QUERY, SecretStr(""))
    for fields in (
        {"product_type": "EVT"},
        {"instrument": "FXT"},
        {"obs_id": "../private"},
        {"detnam": "1"},
    ):
        with pytest.raises(ValidationError):
            LightCurveQuery.model_validate({**PRODUCT_QUERY.model_dump(), **fields})


def test_operations_are_pinned_and_quick_tool_is_unpaginated():
    snapshot = (ROOT / "contracts/ep-openapi.json").read_bytes()
    assert (
        hashlib.sha256(snapshot).hexdigest()
        == "06d9d7ed43f6666aa673599d74ac26c2cce50fbf7dc6b9a93d4593ab9096ee8b"
    )
    contract = json.loads(snapshot)
    for path, operation_id in {
        AUTH_PATH: "notebook_check_auth",
        CANDIDATES_PATH: "notebook_wxt_so_by_time",
        TA_JSON_PATH: "api_bp_so__id__ta_records_get",
        VERSIONS_PATH: "api_bp_obsevation_data_wxt_observation_detail__get",
        PRODUCTS_PATH: "science_mcp_observations__instrument___obs_id__products_get",
    }.items():
        assert contract["paths"][path]["get"]["operationId"] == operation_id
    params = {
        param["name"]
        for param in contract["paths"][CANDIDATES_PATH]["get"]["parameters"]
    }
    assert params == {"start_time", "end_time", "ra", "dec", "radius"}
    assert contract["components"]["securitySchemes"]["tdic-token"]["in"] == "header"


def test_live_snapshot_through_mcp_pagination_and_lookup(monkeypatch):
    monkeypatch.delenv("EP_ARCHIVE_MODE", raising=False)
    seen = []
    handle = candidates([REFERENCE_ROW, {**ROW, "id": 102}])

    def mock(request):
        seen.append(request.url.path)
        return handle(request)

    def make_live(resolver, query, token, *, policy, expires_at):
        assert token.get_secret_value() == TOKEN
        return provider(mock, query=query)

    monkeypatch.setattr("ep_mcp.server.LiveEPProvider", make_live)
    config = parse_config(
        [
            "--ep-mode",
            "live",
            "--ep-start-time",
            START.isoformat(),
            "--ep-end-time",
            END.isoformat(),
        ]
    )
    assert config.archive_mode == "offline"

    async def run():
        async with (
            open_server(parse_config(["--ep-mode", "fixture"])) as fixture_server,
            create_connected_server_and_client_session(
                fixture_server
            ) as fixture_client,
        ):
            fixture_tool = next(
                tool
                for tool in (await fixture_client.list_tools()).tools
                if tool.name == "vet_ep_candidate"
            )
            fixture_reply = await fixture_client.call_tool(
                "vet_ep_candidate", {"candidate_id": "SIM-001"}
            )
            (fixture_resource,) = (
                await fixture_client.read_resource(
                    AnyUrl(fixture_reply.structuredContent["details"]["uri"])
                )
            ).contents
            fixture_dossier = CandidateDossier.model_validate_json(
                fixture_resource.text
            )
        async with (
            open_server(config, credential=EPCredential(SecretStr(TOKEN))) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            first = await client.call_tool("list_ep_candidates", {"limit": 1})
            body = first.structuredContent
            assert body["ep_mode"] == "live" and body["synthetic"]
            assert body["result"]["items"][0]["identity"]["id"] == "101"
            second = await client.call_tool(
                "list_ep_candidates",
                {"limit": 1, "cursor": body["result"]["next_cursor"]},
            )
            assert (
                second.structuredContent["result"]["items"][0]["identity"]["id"]
                == "102"
            )
            assert second.structuredContent["result"]["next_cursor"] is None
            detail = await client.call_tool("get_ep_candidate", {"candidate_id": "101"})
            assert (
                detail.structuredContent["result"]["provenance"]["api"]["field_locator"]
                == "/0"
            )
            links = detail.structuredContent["result"]["products"]
            assert links["light_curve_url"]["url"] == ORIGIN + CURVE_PATH
            assert links["light_curve_url"]["version"] == "v1"
            ta_link = links["ta_records_url"]
            assert ta_link["url"] == ORIGIN + TA_JSON_PATH.format(id=101)
            assert ta_link["access_status"] == "unverified"
            assert "data" not in ta_link and "records" not in ta_link
            invalid = await client.call_tool(
                "get_ep_candidate", {"candidate_id": "SIM-001"}
            )
            assert (
                invalid.isError
                and "decimal candidate" in invalid.structuredContent["warnings"][0]
            )
            absent = await client.call_tool("get_ep_candidate", {"candidate_id": "99"})
            assert not absent.isError and absent.structuredContent["status"] == "empty"
            live_tool = next(
                tool
                for tool in (await client.list_tools()).tools
                if tool.name == "vet_ep_candidate"
            )
            assert live_tool.inputSchema == fixture_tool.inputSchema
            assert live_tool.outputSchema == fixture_tool.outputSchema
            live_reply = await client.call_tool(
                "vet_ep_candidate", {"candidate_id": "101"}
            )
            assert not live_reply.isError
            validator = Draft202012Validator(live_tool.outputSchema)
            validator.validate(fixture_reply.structuredContent)
            validator.validate(live_reply.structuredContent)
            assert live_reply.structuredContent["status"] == "unavailable"
            (live_resource,) = (
                await client.read_resource(
                    AnyUrl(live_reply.structuredContent["details"]["uri"])
                )
            ).contents
            live_dossier = CandidateDossier.model_validate_json(live_resource.text)
            assert (
                fixture_dossier.workflow_version
                == live_dossier.workflow_version
                == "ep-investigation-v1"
            )
            assert live_dossier.association.observation.provenance.api is not None
            assert (
                fixture_dossier.model_dump().keys() == live_dossier.model_dump().keys()
            )

    asyncio.run(run())
    assert seen == [AUTH_PATH, CANDIDATES_PATH] + [AUTH_PATH] * 8
