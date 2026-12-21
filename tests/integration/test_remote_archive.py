"""Synthetic provider mappings and fallback. No live data."""

import asyncio
import json
from unittest.mock import AsyncMock
from types import SimpleNamespace

import pytest

from ep_mcp.adapters import nadc, remote_archive as adapter
from ep_mcp.adapters.rosat_priority import prefer_rosat, Result
from ep_mcp.models.archive import Cone
from ep_mcp.models import ProviderOutcome
from ep_mcp.models.remote_archive import ArchiveLookup
from ep_mcp.services.investigation import ArchiveBudget
from ep_mcp.services.remote_archive import lookup


def query(dataset):
    return ArchiveLookup(
        dataset=dataset,
        position=dict(ra_deg=12.0, dec_deg=20.0, frame="ICRS"),
        radius_arcsec=None if dataset == "hiligt" else 36.0,
        window=dict(start="2024-01-01T00:00:00Z", end="2024-01-02T00:00:00Z")
        if dataset == "alerts"
        else None,
    )


def synthetic(q):
    if q.dataset == "rosat_2rxs":
        return dict(
            status="ok",
            query=adapter.arguments(q),
            errors=[],
            warnings=[],
            data=dict(
                catalog_status=dict(
                    rass2rxs=dict(
                        status="ok", possibly_truncated=False, detection_count=1
                    )
                ),
                provider_status=dict(heasarc=dict(status="ok")),
                detections=[
                    dict(
                        source_name="synthetic",
                        catalog="rass2rxs",
                        is_upper_limit=False,
                        quantity_kind="count_rate",
                        unit="count/s",
                        energy_band="0.1-2.4 keV",
                        value=0.0,
                        error=0.1,
                        ra_deg=12.0,
                        dec_deg=20.0,
                    )
                ],
            ),
        )
    if q.dataset == "alerts":
        row = dict(
            alert_id="1",
            alert_from="GCN Circular",
            datetime="2024-01-01 12:00:00",
            ra=12.0,
            dec=20.0,
            event_name="synthetic",
            title="test",
        )
        return dict(msg="success", result=[row, row, dict(row, alert_id="2", ra=25.0)])
    if q.dataset == "hiligt":
        return dict(
            SwiftXRT=[
                dict(soft_flux="< 2e-12"),
                dict(soft_flux=None),
                dict(soft_flux="1 +/- 0.2"),
            ]
        )
    return dict(
        code=200,
        data=[
            dict(
                source_id="synthetic",
                ra=12.0,
                dec=20.0,
                ph_qual="UUUU",
                cc_flags="0000",
                w1_mag=0.0,
                w2_mag=None,
                w3_mag=1.0,
                w4_mag=2.0,
            )
        ],
    )


@pytest.mark.parametrize("dataset", adapter.TOOLS)
def test_routes(dataset, monkeypatch):
    q = query(dataset)
    request = AsyncMock(return_value=json.dumps(synthetic(q)))
    monkeypatch.setattr(nadc, "_request", request)
    archives = SimpleNamespace(
        public_live=True,
        nadc_first=True,
        gcn=SimpleNamespace(budget=ArchiveBudget(3, asyncio.Semaphore(1))),
    )
    direct = AsyncMock()
    monkeypatch.setattr("ep_mcp.services.remote_archive._direct", direct)
    result = asyncio.run(lookup(q, archives))
    assert (
        len(result.records) == 1 and result.route == "nadc" and result.response_sha256
    )
    assert request.await_args.args[1] == adapter.TOOLS[dataset]
    if dataset == "alerts":
        assert request.await_args.args[0]["radius"] == 0.01
    direct.assert_not_awaited()
    direct.return_value = result.model_copy(update={"route": "native", "warnings": []})
    request.side_effect = TimeoutError
    fallback = asyncio.run(lookup(q, archives))
    assert fallback.route == "native" and "TimeoutError" in fallback.warnings[0]
    archives.nadc_first = False
    asyncio.run(lookup(q, archives))
    assert request.await_count == 2


def test_irsa(monkeypatch):
    raw = b"source_id,ra,dec,w1mpro,w2mpro,w3mpro,w4mpro,ph_qual,cc_flags\ntest,12,20,0,,2,3,UUUU,0000\n"
    get = AsyncMock(return_value=raw)
    monkeypatch.setattr(adapter.ArchiveHTTP, "get", get)
    result = asyncio.run(adapter.irsa(query("allwise")))
    assert result.records[0]["w1_mag"] == 0 and result.records[0]["w2_mag"] is None
    assert "0.01)" in get.await_args.args[1]["QUERY"]


def test_reject_wrong_units():
    q = query("rosat_2rxs")
    response = synthetic(q)
    response["data"]["detections"][0]["unit"] = "erg/s"
    with pytest.raises(ValueError):
        adapter._parse(q, response)


def test_explicit_atel_source_and_no_gcn_fallback(monkeypatch):
    q = query("alerts").model_copy(update={"alert_from": "atel"})
    assert adapter.arguments(q)["alert_from"] == "atel"
    data = synthetic(q)
    with pytest.raises(ValueError, match="Unexpected alert source"):
        adapter._parse(q, data)
    data["result"] = [dict(data["result"][0], alert_from="ATel")]
    request = AsyncMock(return_value=json.dumps(data))
    monkeypatch.setattr(nadc, "_request", request)
    gcn = SimpleNamespace(budget=ArchiveBudget(3, asyncio.Semaphore(1)), run=AsyncMock())
    archives = SimpleNamespace(public_live=True, nadc_first=True, gcn=gcn)
    result = asyncio.run(lookup(q, archives))
    assert result.records[0]["alert_from"] == "ATel"
    request.side_effect = [TimeoutError(), json.dumps(data)]
    recovered = asyncio.run(lookup(q, archives))
    assert recovered.records[0]["alert_from"] == "ATel"
    assert "attempt 1" in recovered.warnings[-1]
    request.side_effect = TimeoutError
    failure = asyncio.run(lookup(q, archives))
    assert failure.status == "unavailable" and not failure.records
    gcn.run.assert_not_awaited()


def test_rosat_flux_supplement_and_fallback(monkeypatch):
    q = query("rosat_2rxs")
    request = AsyncMock(return_value=json.dumps(synthetic(q)))
    monkeypatch.setattr(nadc, "_request", request)
    region = Cone(center=q.position, radius=36.0, unit="arcsec")
    native = AsyncMock(side_effect=TimeoutError)
    search = prefer_rosat(native, 30)
    partial = asyncio.run(search(region))
    assert (
        partial.outcome.status == "partial" and partial.items[0].measurement.value == 0
    )
    rate = partial.items[0].model_copy(deep=True)
    rate.provenance[0].extraction_method = "synthetic direct"
    rate.position.ra_deg = 12.000001
    flux = rate.model_copy(deep=True)
    flux.quantity = "energy_flux"
    flux.measurement.unit = "erg cm^-2 s^-1"
    native.side_effect = None
    native.return_value = Result(
        request_id="synthetic",
        items=[rate, flux],
        outcome=ProviderOutcome(
            provider="ROSAT",
            release="2RXS",
            operation="cone_search",
            status="ok",
            query={},
        ),
    )
    direct = native.return_value.model_copy(deep=True)
    merged = asyncio.run(search(region))
    assert len(merged.items) == 2 and merged.items[1].quantity == "energy_flux"
    assert merged.items[0].position.ra_deg == 12.000001
    assert len(merged.items[0].provenance) == 2
    assert merged.outcome.query["count_rate_provider"] == "NADC MCP"
    native.return_value = direct.model_copy(deep=True)
    native.return_value.items[0].measurement.value = 1.0
    mismatch = asyncio.run(search(region))
    assert (
        mismatch.items[0].measurement.value == 1 and "disagree" in mismatch.warnings[0]
    )
    request.side_effect = TimeoutError
    native.return_value = direct
    assert "fallback" in asyncio.run(search(region)).warnings[0]


@pytest.mark.parametrize("dataset", ["alerts", "rosat_2rxs", "hiligt"])
def test_empty_nadc_preserves_direct_scope(dataset, monkeypatch):
    q = query(dataset)
    data = synthetic(q)
    if dataset == "alerts":
        data["result"] = []
    elif dataset == "hiligt":
        data = {"RosatSurvey": [{"soft_flux": None}]}
    else:
        data["status"] = "no_match"
    monkeypatch.setattr(nadc, "_request", AsyncMock(return_value=json.dumps(data)))
    page = SimpleNamespace(
        model_dump=lambda **kwargs: {"next_cursor": "synthetic"},
        outcome=SimpleNamespace(status="empty"),
        items=[],
        query_complete=True,
    )
    gcn = SimpleNamespace(
        budget=ArchiveBudget(3, asyncio.Semaphore(1)), run=AsyncMock(return_value=page)
    )
    survey = SimpleNamespace(
        capabilities=SimpleNamespace(release="2RXS"), run=AsyncMock(return_value=page)
    )
    archives = SimpleNamespace(
        public_live=True,
        nadc_first=True,
        gcn=gcn,
        surveys=[survey],
        point_history=AsyncMock(return_value=[page]),
    )
    result = asyncio.run(lookup(q, archives))
    assert result.route == "native" and "fallback" in result.warnings[-1]
    if dataset == "alerts":
        assert result.status == "partial" and result.records[0]["next_cursor"]
        assert gcn.run.await_args.args[0].window == q.window
    elif dataset == "hiligt":
        archives.point_history.assert_awaited_once_with(q.position)
    else:
        assert survey.run.await_args.args[0].radius == q.radius_arcsec


def test_irsa_failure_is_not_empty(monkeypatch):
    monkeypatch.setattr(
        nadc, "_request", AsyncMock(return_value='{"code":200,"data":[]}')
    )
    monkeypatch.setattr(adapter, "irsa", AsyncMock(side_effect=TimeoutError))
    archives = SimpleNamespace(
        public_live=True,
        nadc_first=True,
        gcn=SimpleNamespace(budget=ArchiveBudget(3, asyncio.Semaphore(1))),
    )
    result = asyncio.run(lookup(query("allwise"), archives))
    assert result.status == "unavailable" and len(result.warnings) == 2
