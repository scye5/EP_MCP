"""SIMBAD TAP contract tests with invented responses and no network access."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from ep_mcp.adapters import simbad


@pytest.fixture
def body():
    path = Path(__file__).parents[1] / "fixtures/simbad_synthetic_cone.json"
    return json.loads(path.read_text())


@pytest.fixture
def fetch():
    with patch.object(simbad, "_fetch") as mock, patch.object(simbad.time, "sleep"):
        yield mock


def cone(limit=5):
    return simbad.SimbadProvider(limit=limit).cone_search(359.99, 0, 0.05)


def test_cone_projection(body, fetch):
    fetch.return_value = json.dumps(body).encode()
    result = cone()
    assert result.status == "ok"
    assert result.response_sha256 == hashlib.sha256(fetch.return_value).hexdigest()
    assert result.retrieved_at and result.endpoint == simbad.ENDPOINT
    star, galaxy = result.matches
    assert star.oid != galaxy.oid
    assert star.separation_arcsec == galaxy.separation_arcsec == pytest.approx(72)
    assert (
        star.main_id,
        star.otype,
        star.sp_type,
        star.sp_bibcode,
        star.coo_bibcode,
    ) == ("Synthetic A", "*", "K5", "synthetic-spectrum", "synthetic-coordinates")
    assert galaxy.sp_type is None
    assert (galaxy.morph_type, galaxy.morph_bibcode) == ("Sa", "synthetic-morphology")
    args = parse_qs(urlsplit(fetch.call_args.args[0]).query)
    assert args["MAXREC"] == ["6"]
    assert "CIRCLE('ICRS', 359.99, 0, 0.05)" in args["QUERY"][0]
    assert result.model_validate_json(result.model_dump_json()) == result


def test_literal_identifier(body, fetch):
    body["metadata"].append({"name": "matched_id"})
    body["data"] = [body["data"][0] + ["O'Brien"]]
    fetch.return_value = json.dumps(body).encode()
    result = simbad.SimbadProvider().resolve_name("O'Brien")
    assert result.status == "ok"
    assert result.matches[0].matched_id == "O'Brien"
    assert result.matches[0].separation_arcsec is None
    assert "i.id='O''Brien'" in result.query["adql"]


def test_empty_limit_and_bad_row(body, fetch):
    fetch.return_value = json.dumps(body).encode()
    result = cone(limit=1)
    assert result.status == "partial" and len(result.matches) == 1
    body["data"][0][2] = 360
    fetch.return_value = json.dumps(body).encode()
    result = cone()
    assert result.status == "partial" and [r.oid for r in result.matches] == [2]
    body["data"] = []
    fetch.return_value = json.dumps(body).encode()
    result = cone()
    assert result.status == "empty" and result.coverage == "unknown"


@pytest.mark.parametrize(
    "data", [b"{", b'{"metadata":[],"data":[]}', b"{}", b"<html/>"]
)
def test_incomplete_response(fetch, data):
    fetch.return_value = data
    result = cone()
    assert (result.status, result.failure_kind) == ("partial", "incomplete")


def test_wrong_unit(body, fetch):
    body["metadata"][2]["unit"] = "arcmin"
    fetch.return_value = json.dumps(body).encode()
    assert cone().failure_kind == "incomplete"


@pytest.mark.parametrize(
    "failure,kind,attempts",
    [
        (URLError("offline"), "network", 2),
        (TimeoutError(), "network", 2),
        (HTTPError(simbad.ENDPOINT, 503, "busy", {}, None), "service", 2),
        (HTTPError(simbad.ENDPOINT, 400, "bad query", {}, None), "service", 1),
    ],
)
def test_failure_classes(fetch, failure, kind, attempts):
    fetch.side_effect = failure
    result = cone()
    assert (result.status, result.failure_kind) == ("unavailable", kind)
    assert fetch.call_count == attempts


def test_recovered_retry_and_tap_error(fetch, body):
    fetch.side_effect = [TimeoutError(), json.dumps(body).encode()]
    result = cone()
    assert result.status == "ok" and result.failure_kind is None
    fetch.side_effect = None
    fetch.return_value = b'<VOTABLE><RESOURCE><INFO name="QUERY_STATUS" value="ERROR">bad column</INFO></RESOURCE></VOTABLE>'
    result = cone()
    assert (result.status, result.failure_kind, result.detail) == (
        "unavailable",
        "service",
        "bad column",
    )


def test_invalid_input(fetch):
    provider = simbad.SimbadProvider()
    for args in [(360, 0, 1), (2, 91, 1), (2, 0, 0), (2, 0, 2), (float("nan"), 0, 1)]:
        assert provider.cone_search(*args).status == "invalid_input"
    assert provider.resolve_name(" ").status == "invalid_input"
    fetch.assert_not_called()


def test_replay_live_query_chain(monkeypatch):
    """Match the complete outbound TAP request before serving its captured bytes."""
    from io import BytesIO

    folder = Path(__file__).resolve().parents[2] / "Simbad/fixtures/2026-12-01"
    captures = json.loads((folder / "requests.json").read_text())
    pending = iter(("name", "cone", "empty"))

    def replay(url, timeout):
        capture = next(pending)
        expected = captures[capture]
        actual_url, expected_url = urlsplit(url), urlsplit(expected["url"])
        assert actual_url[:3] == expected_url[:3]
        assert parse_qs(actual_url.query, strict_parsing=True) == parse_qs(
            expected_url.query
        )
        assert timeout == 30
        data = (folder / f"{capture}.json").read_bytes()
        assert hashlib.sha256(data).hexdigest() == expected["sha256"]
        response = BytesIO(data)
        response.headers = {"Content-Length": str(len(data))}
        return response

    monkeypatch.setattr(simbad, "urlopen", replay)
    provider = simbad.SimbadProvider(limit=10, timeout=30, retries=0)
    named = provider.resolve_name("HD 283750")
    assert named.status == "ok" and len(named.matches) == 1
    star = named.matches[0]
    assert (star.oid, star.matched_id, star.sp_type) == (717335, "HD 283750", "K2.5Ve")
    nearby = provider.cone_search(star.ra, star.dec, 5 / 3600)
    assert nearby.status == "ok"
    assert {(r.oid, r.main_id) for r in nearby.matches} == {
        (717335, "HD 283750"),
        (3714219, "HD 283750b"),
    }
    assert all(r.separation_arcsec == 0 for r in nearby.matches)
    empty = provider.resolve_name("EP-MCP fixture nonexistent identifier")
    assert empty.status == "empty" and empty.coverage == "unknown" and not empty.matches
    assert [r.response_sha256 for r in (named, nearby, empty)] == [
        captures[k]["sha256"] for k in ("name", "cone", "empty")
    ]
    assert next(pending, None) is None


@pytest.mark.parametrize(
    "config", [{"limit": 0}, {"limit": 101}, {"timeout": 0}, {"retries": 2}]
)
def test_invalid_budget(config):
    with pytest.raises(ValueError):
        simbad.SimbadProvider(**config)


@pytest.mark.parametrize(
    "fault", ["frame", "metadata", "short_row", "null_coordinate", "outside"]
)
def test_corrupted_cone_fixture(body, fetch, fault):
    if fault == "frame":
        body["metadata"][2]["utype"] = "unknown"
    elif fault == "metadata":
        body["metadata"][1] = None
    elif fault == "short_row":
        body["data"][0].pop()
    elif fault == "null_coordinate":
        body["data"][0][2] = None
    else:
        body["data"][0][2] = 180
    fetch.return_value = json.dumps(body).encode()
    result = cone()
    assert (result.status, result.failure_kind) == ("partial", "incomplete")
    assert [row.oid for row in result.matches] == (
        [] if fault in ("frame", "metadata") else [2]
    )


def test_missing_matched_identifier(body, fetch):
    body["metadata"].append({"name": "matched_id"})
    body["data"] = [body["data"][0] + [None]]
    fetch.return_value = json.dumps(body).encode()
    result = simbad.SimbadProvider().resolve_name("Synthetic A")
    assert result.status == "partial" and not result.matches


@pytest.mark.parametrize("length", ["1", None])
def test_response_byte_bounds(monkeypatch, length):
    from io import BytesIO

    stream = BytesIO(b"abc")
    stream.headers = {"Content-Length": length} if length else {}
    monkeypatch.setattr(simbad, "BYTE_LIMIT", 2 if length is None else 10)
    monkeypatch.setattr(simbad, "urlopen", lambda url, timeout: stream)
    result = cone()
    assert result.status == "partial" and result.failure_kind == "incomplete"


@pytest.mark.parametrize(
    "filename", ["hd283750.json", "empty.json", "cone_hd283750.json"]
)
def test_legacy_projection_cannot_establish_current_query_outcome(filename, fetch):
    folder = Path(__file__).resolve().parents[2] / "Simbad/fixtures"
    fetch.return_value = (folder / filename).read_bytes()
    provider = simbad.SimbadProvider()
    if filename.startswith("cone"):
        result = provider.cone_search(69.226, 27.135, 0.0833)
    else:
        result = provider.resolve_name(
            "HD 283750"
            if filename.startswith("hd")
            else "EP-MCP fixture nonexistent identifier"
        )
    assert result.status == "partial" and not result.matches
    assert (
        result.failure_kind == "incomplete" and "unexpected column set" in result.detail
    )


def test_async_shared_catalogue_preserves_rows_and_limit(body):
    import asyncio
    from ep_mcp.adapters.providers import CatalogueProvider
    from ep_mcp.models.archive import Cone, EquatorialPosition

    import httpx

    body["metadata"].extend(
        {"name": k, "unit": v} for k, v in simbad.ELLIPSE_UNITS.items()
    )
    for native_row in body["data"]:
        native_row.extend([0.1, 0.05, 10])
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=body))
    provider: CatalogueProvider = simbad.AsyncSimbadProvider(
        limit=1, transport=transport
    )
    result = asyncio.run(
        provider.cone_search(
            Cone(
                center=EquatorialPosition(ra_deg=359.99, dec_deg=0, frame="ICRS"),
                radius=3,
                unit="arcmin",
            )
        )
    )
    assert result.truncated and result.outcome.status == "partial"
    (star,) = result.items
    assert (
        star.name == "Synthetic A"
        and star.original["sp_bibcode"] == "synthetic-spectrum"
    )
    assert star.separation_arcsec == pytest.approx(72)
    assert (
        star.localization.radius_arcsec is None and star.provenance[0].response_sha256
    )
    assert star.localization.original["coo_err_min"] == 0.05


def test_async_keyset_replays_boundary_and_preserves_previous_rows(body):
    import asyncio

    import httpx

    from ep_mcp.models.archive import Cone, EquatorialPosition

    body["metadata"].extend(
        {"name": k, "unit": v} for k, v in simbad.ELLIPSE_UNITS.items()
    )
    template = body["data"][0] + [0.1, 0.05, 10]
    pages = iter([[1, 2, 3, 4], [3, 4, 5, 6], [6, 7]])

    def reply(req):
        adql = req.url.params["QUERY"]
        assert "b.oid + 0 AS cone_sort" in adql
        assert adql.endswith("ORDER BY cone_sort")
        ids = next(pages)
        if ids[0] != 1:
            assert "AND b.oid > " in adql
        return httpx.Response(
            200,
            json={
                "metadata": [*body["metadata"], {"name": "cone_sort"}],
                "data": [[oid, *template[1:], oid] for oid in ids],
            },
        )

    async def run():
        async with simbad.AsyncSimbadProvider(
            limit=8, page_size=3, transport=httpx.MockTransport(reply)
        ) as provider:
            return await provider.cone_search(
                Cone(
                    center=EquatorialPosition(ra_deg=359.99, dec_deg=0, frame="ICRS"),
                    radius=3,
                    unit="arcmin",
                )
            )

    result = asyncio.run(run())
    assert [r.original["oid"] for r in result.items] == list(range(1, 8))
    assert (
        result.query_complete and result.returned_count == 7 and result.query_limit == 8
    )
    assert len(result.evidence) == 3 and not result.truncated


@pytest.mark.parametrize("primary_reply", ["timeout", "bad_request", "empty"])
def test_async_mirror_fallback_requires_a_transient_first_page_failure(body, primary_reply):
    import asyncio

    import httpx

    from ep_mcp.models.archive import Cone, EquatorialPosition

    metadata = [
        *body["metadata"],
        *({"name": key, "unit": unit} for key, unit in simbad.ELLIPSE_UNITS.items()),
        {"name": "cone_sort"},
    ]
    first = body["data"][0]
    hosts = []

    def reply(request):
        hosts.append(request.url.host)
        adql = request.url.params["QUERY"]
        assert adql.endswith("ORDER BY cone_sort")
        assert "b.oid >" not in adql
        if request.url.host == "simbad.idia.ac.za":
            if primary_reply == "timeout":
                raise httpx.ReadTimeout("test timeout", request=request)
            if primary_reply == "bad_request":
                return httpx.Response(400)
            return httpx.Response(200, json={"metadata": metadata, "data": []})
        return httpx.Response(
            200,
            json={"metadata": metadata, "data": [[*first, 0.1, 0.05, 10, first[0]]]},
        )

    async def run():
        async with (
            simbad.AsyncSimbadProvider(
                limit=2,
                page_size=1,
                mirror="harvard",
                transport=httpx.MockTransport(reply),
            ) as backup,
            simbad.AsyncSimbadProvider(
                limit=2,
                page_size=1,
                policy=simbad.HttpPolicy(retries=0),
                fallback=backup,
                transport=httpx.MockTransport(reply),
            ) as primary,
        ):
            return await primary.cone_search(
                Cone(
                    center=EquatorialPosition(ra_deg=359.99, dec_deg=0, frame="ICRS"),
                    radius=3,
                    unit="arcmin",
                )
            )

    result = asyncio.run(run())
    if primary_reply == "timeout":
        assert hosts == ["simbad.idia.ac.za", "simbad.cfa.harvard.edu"]
        assert result.query_complete
        (star,) = result.items
        assert "simbad.cfa.harvard.edu" in star.provenance[0].source_url
        attempts = result.outcome.query["mirror_attempts"]
        assert [attempt["status"] for attempt in attempts] == ["unavailable", "ok"]
        assert attempts[0]["endpoint"] == simbad.ENDPOINT
        assert "timeout" in attempts[0]["detail"]
        assert attempts[1]["endpoint"] == result.endpoint
    else:
        assert hosts == ["simbad.idia.ac.za"]
        assert "mirror_attempts" not in result.outcome.query
        assert result.outcome.status == (
            "empty" if primary_reply == "empty" else "unavailable"
        )
