"""Check the remote runner against private, previously captured real WXT results."""

import asyncio
import hashlib
import json
import random
from types import SimpleNamespace

import pytest
import httpx

from ep_mcp.repositories.results import ResultStore
from run_http_first_five import HERE, TOOLS, CheckError, check_result, first_five, read_detail, read_rpc

EXPORT = HERE / "candidates.json"
pytestmark = pytest.mark.skipif(not EXPORT.exists(), reason="Private WXT export absent")


@pytest.mark.parametrize("corrupt", [False, True])
def test_read_detail_reassembles_and_verifies_pages(tmp_path, corrupt):
    raw = json.dumps({"text": "探测" * 80}, ensure_ascii=False)
    chunks = [raw[index:index + 10] for index in range(0, len(raw), 10)]
    assert len(chunks) > 16
    digest = hashlib.sha256(raw.encode()).hexdigest()
    uri = "ep://results/example"
    seen = []

    class Session:
        async def read_resource(self, requested):
            page = int(str(requested).rsplit("/", 1)[1])
            seen.append(page)
            item = dict(
                snapshot_id="example", page=page, page_count=len(chunks), sha256=digest,
                text=chunks[page - 1] if not (corrupt and page == 3) else "corrupt",
                next_uri=f"{uri}/pages/{page + 1}" if page < len(chunks) else None,
            )
            return SimpleNamespace(contents=[SimpleNamespace(text=json.dumps(item))])

    body = {
        "result": {"dossier_sha256": digest},
        "details": {"uri": uri, "first_page_uri": uri + "/pages/1",
                    "snapshot_id": "example", "page_count": len(chunks)},
    }
    output = tmp_path / "dossier.json"
    if corrupt:
        with pytest.raises(CheckError, match="Resource checksum mismatch"):
            asyncio.run(read_detail(Session(), body, output))
        assert not output.exists()
    else:
        assert asyncio.run(read_detail(Session(), body, output)) == json.loads(raw)
        assert sorted(seen) == list(range(1, len(chunks) + 1))
        assert output.read_text(encoding="utf-8") == raw


def test_discovery_retries_an_incomplete_transport_in_the_same_session():
    request_ids = []

    async def handle(request):
        assert request.headers["Mcp-Session-Id"] == "session"
        data = json.loads(request.content)
        assert data["method"] == "tools/list"
        request_ids.append(data["id"])
        if len(request_ids) == 1:
            raise httpx.RemoteProtocolError("response ended early", request=request)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": data["id"], "result": {"tools": []}})

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await read_rpc(client, "https://localhost/mcp", "session", "2025-11-25", "tools/list", {})

    assert asyncio.run(check()) == {"tools": []}
    assert len(set(request_ids)) == 2


def test_read_detail_checks_and_reassembles_compressed_chunks(tmp_path):
    payload = {"evidence": random.Random(0).randbytes(48_000).hex()}
    raw = json.dumps(payload)
    store = ResultStore()
    snapshot_id = store.save(raw)
    assert snapshot_id is not None and store.chunk_count(snapshot_id) > 1
    uri = "ep://results/" + snapshot_id

    class Session:
        async def read_resource(self, requested):
            index = int(str(requested).rsplit("/", 1)[1])
            return SimpleNamespace(contents=[SimpleNamespace(text=json.dumps(store.chunk(snapshot_id, index)))])

    body = {
        "result": {"dossier_sha256": hashlib.sha256(raw.encode()).hexdigest()},
        "details": {"uri": uri, "page_count": 24, "first_chunk_uri": uri + "/chunks/1",
                    "chunk_count": store.chunk_count(snapshot_id), "snapshot_id": snapshot_id},
    }
    out = tmp_path / "dossier.json"
    assert asyncio.run(read_detail(Session(), body, out)) == payload
    assert out.read_text() == raw


def test_selection() -> None:
    assert (
        first_five(EXPORT)
        == json.loads(EXPORT.read_text(encoding="utf-8-sig"))["records"][:5]
    )


@pytest.mark.parametrize("index", range(5))
def test_real_reports(index: int) -> None:
    row = first_five(EXPORT)[index]
    cid = str(row["id"])
    runs = HERE / "runs"
    directory = runs / "shortcut-nine-2026-12-09" / f"{cid}-01"
    if not directory.exists():
        directory = runs / "live"
    transcript = directory / "mcp-transcript.jsonl"
    if (
        not transcript.exists()
        or not (directory / "resources" / f"{cid}-vet.json").exists()
    ):
        pytest.skip("Private archive capture absent")
    checked = set()
    with transcript.open(encoding="utf-8") as stream:
        for line in stream:
            call = json.loads(line)
            if call["method"] != "tools/call":
                continue
            args = call["arguments"]
            name = args["name"]
            if name not in TOOLS or args["arguments"].get("candidate_id") != cid:
                continue
            body = call["response"]["structuredContent"]
            assert body["archive_mode"] == "live" and body["synthetic"] is False
            detail = {}
            if name != TOOLS[0]:
                suffix = "validation" if name == TOOLS[1] else "vet"
                path = directory / "resources" / f"{cid}-{suffix}.json"
                detail = json.loads(path.read_text(encoding="utf-8"))
            gaps = check_result(row, name, body, detail)
            if name == TOOLS[0]:
                with pytest.raises(CheckError, match="Identity mismatch"):
                    check_result(
                        first_five(EXPORT)[(index + 1) % 5], name, body, detail
                    )
            if name == TOOLS[2] and body["status"] == "partial":
                assert gaps
            checked.add(name)
    assert checked == set(TOOLS)


def test_dossier_summary_retains_limit_significance() -> None:
    from datetime import UTC, datetime

    from ep_mcp.services.assessment import CandidateDossier
    from ep_mcp.services.candidate_investigation import (
        CandidateInvestigation,
        InvestigationExecution,
    )
    from ep_mcp.tools.schemas import DossierSummary

    capture = (
        HERE
        / "runs"
        / "gateway-codex-1797921836410"
        / "audit"
        / "3181392-vet_ep_candidate.json"
    )
    if not capture.exists():
        pytest.skip("Private archive capture absent")
    dossier = CandidateDossier.model_validate_json(capture.read_bytes())
    summary = DossierSummary.from_investigation(
        CandidateInvestigation(
            dossier,
            InvestigationExecution(
                started_at=datetime.now(UTC),
                elapsed_seconds=0,
                target_source="provider_snapshot",
            ),
        )
    )
    limit = next(
        row for row in summary.historical_flux_examples if row.kind == "upper_limit"
    )
    assert limit.confidence is None
    assert (
        limit.confidence_convention
        == "HiLIGT reported upper-limit significance 3 sigma"
    )
    assert limit.value == pytest.approx(4.1653844401e-13)
    assert limit.band is not None and limit.band.low_kev == 0.2
    assert limit.evidence_id and limit.spectral_model


def test_nadc_gaia_preserves_truncation_and_provenance() -> None:
    from ep_mcp.adapters.nadc import URL, _parse
    from ep_mcp.models.archive import Cone, EquatorialPosition

    paths = sorted(
        (HERE / "runs").glob("gateway-regression-nadc-*/nadc-gaia-3181392.json")
    )
    if not paths:
        pytest.skip("Private live NADC capture absent")
    raw = paths[-1].read_text(encoding="utf-8-sig")
    args = {
        "ra_deg": 83.63,
        "dec_deg": 18.475,
        "radius_arcsec": 210,
        "catalogs": ["gaia_dr3"],
    }
    cone = Cone(
        center=EquatorialPosition(ra_deg=83.63, dec_deg=18.475, frame="ICRS"),
        radius=210,
        unit="arcsec",
    )
    result = _parse(raw, cone, "Gaia", 500, args)
    assert result.outcome.status == "partial"
    assert result.outcome.release == "DR3"
    assert result.truncated and len(result.items) == 100
    assert all(item.name.startswith("Gaia DR3 ") for item in result.items)
    assert all(item.provenance[0].source_url == URL for item in result.items)
    assert all(item.localization.reference_epoch is None for item in result.items)


def test_ep260927a_nadc_erosita_mapping_and_fallback() -> None:
    import asyncio
    from ep_mcp.adapters.nadc_erosita import parse_erosita
    from ep_mcp.adapters.runtime import prefer_erosita_catalogue
    from ep_mcp.models import ProviderOutcome
    from ep_mcp.models.archive import (
        ArchiveQueryResult,
        Cone,
        EquatorialPosition,
        XRayMeasurement,
    )

    captures = sorted((HERE / "runs").glob("ep260927a-diagnostics-*/diagnostics.jsonl"))
    if not captures:
        pytest.skip("Private live EP260927a diagnostic absent")
    response = next(
        json.loads(line)["body"]
        for line in captures[-1].read_text(encoding="utf-8-sig").splitlines()
        if json.loads(line)["name"] == "query_counterpart_candidates"
    )
    args = {
        "ra_deg": 31.833,
        "dec_deg": -27.169,
        "radius_arcsec": 210,
        "catalogs": ["erosita"],
    }
    region = Cone(
        center=EquatorialPosition(ra_deg=31.833, dec_deg=-27.169, frame="ICRS"),
        radius=210,
        unit="arcsec",
    )
    positive = parse_erosita(json.dumps(response), region, 25, args)
    assert positive.outcome.status == "ok" and positive.query_complete
    item = positive.items[0]
    assert item.provenance[0].record_id == "1eRASS J020729.2-271052"
    assert item.original["row"]["APE_POIS_P5"] == "NaN"
    assert item.measurement.value == pytest.approx(4.32854924e-13, rel=1e-5, abs=0)
    assert (
        item.band.high_kev == 2.3
        and item.confidence_convention == "1-sigma combined flux error"
    )
    invocations = []

    async def unavailable(cone):
        invocations.append("unavailable")
        return ArchiveQueryResult[XRayMeasurement](
            request_id="transport-failure",
            outcome=ProviderOutcome(
                provider="eROSITA",
                operation="cone_search",
                query={},
                status="unavailable",
            ),
        )

    async def nadc(cone):
        invocations.append("nadc")
        return positive.model_copy(deep=True)

    async def complete(cone):
        invocations.append("complete")
        return positive.model_copy(deep=True)

    result = asyncio.run(
        prefer_erosita_catalogue(region, unavailable, unavailable, nadc)
    )
    assert invocations == ["unavailable", "unavailable", "nadc"]
    assert result.items == positive.items and result.query_complete
    invocations.clear()
    asyncio.run(prefer_erosita_catalogue(region, unavailable, complete, nadc))
    assert invocations == ["unavailable", "complete"]
