"""Synthetic public alert captures and typed MCP alert lookup inputs."""

import asyncio
import base64
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from jsonschema import Draft202012Validator
from mcp import types
from pydantic import ValidationError

from ep_mcp.adapters.atel import ATelProvider
from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.config import parse_config
from ep_mcp.models.archive import TimeWindow
from ep_mcp.models.ep_alerts_plans import EPAlertLookup
from ep_mcp.server import open_server
from ep_mcp.services.ep_alerts import EPAlertLookupService

STAMP = datetime(2040, 4, 12, 15, 31, tzinfo=UTC)
WINDOW = TimeWindow(start=STAMP, end=STAMP)
POLICY = HttpPolicy(interval_seconds=0, retries=0)


def atel_index() -> str:
    rows = [
        f'<tr><td class="num">{identifier}</td><td class="title">EP400412A: Synthetic ATel</td>'
        f'<td class="author">Synthetic Team <em>12 Apr 2040; 15:{minute} UT</em></td></tr>'
        for identifier, minute in [(102, 32), (101, 31)]
    ]
    return "2 Selected of 1000 Telegrams <table>" + "".join(rows) + "</table>"


def test_gcn_lookup_matches_identifier_namespaces_and_maps_reported_values():
    def transport(request):
        if request.url.path == "/circulars":
            assert request.url.params["query"] in ('"06800000001"', '"21"')
            return httpx.Response(
                200,
                text=(
                    '<script>window.__remixContext = {"state":{"loaderData":'
                    '{"routes/circulars._archive._index":{"totalItems":1}}}};</script>'
                    '<a href="/circulars/901">Synthetic Circular</a>'
                ),
            )
        assert request.url.path == "/circulars/901.json"
        return httpx.Response(
            200,
            json={
                "circularId": 901,
                "eventId": "EP400412a",
                "subject": "Synthetic EP400412a",
                "version": 2,
                "createdOn": int(STAMP.timestamp() * 1000),
                "body": (
                    "Synthetic report (ObsID: 06800000001; SO ID=21; EP candidate ID: 15). "
                    "It was detected at 2040-04-12 15:30:10 (UTC). "
                    "R.A. = 120.5 deg, DEC = -12 deg (J2000) with an uncertainty of "
                    "3.1 arcmin (radius, 90% C.L. statistical and systematic). "
                    "The detection significance is reported elsewhere. Detection significance: 6.3 sigma."
                ),
            },
        )

    async def check():
        async with GcnProvider(
            policy=POLICY, transport=httpx.MockTransport(transport)
        ) as gcn:
            service = EPAlertLookupService(gcn=gcn)
            result = await service.lookup(
                EPAlertLookup(
                    obs_id="06800000001",
                    so_id=21,
                    id=15,
                    window=WINDOW,
                    sources=("gcn", "ep_fxt"),
                )
            )
            gcn_result, fxt = result.sources
            assert gcn_result.status == "ok" and gcn_result.items
            assert fxt.status == "unsupported" and fxt.items is None
            row = gcn_result.items[0]
            assert row.obs_id == "06800000001" and row.so_id == "21" and row.id == "15"
            assert row.publication_id == "901" and row.revision == 2
            assert row.issued_epoch and row.issued_epoch.value == STAMP.isoformat()
            assert (
                row.trigger_epoch and row.trigger_epoch.value == "2040-04-12T15:30:10Z"
            )
            assert row.position and row.position.frame == "FK5_J2000"
            assert row.position.ra_deg == 120.5 and row.position.dec_deg == -12
            assert row.uncertainty and row.uncertainty.systematic_included
            assert row.uncertainty.radius_arcsec == 186
            assert row.uncertainty.containment_probability == 0.9
            assert row.significance and row.significance.value == 6.3
            assert row.model_dump()["pos_err"]["reported_unit"] == "arcmin"
            assert row.provenance and row.provenance.record_id == "901"

            wrong = await service.lookup(
                EPAlertLookup(so_id=21, id=21, sources=("gcn",))
            )
            assert wrong.sources[0].status == "empty" and wrong.sources[0].items == ()

    asyncio.run(check())


def test_atel_search_uses_archive_form_and_checks_exact_publication_window():
    def transport(request):
        if request.method == "POST":
            submitted = parse_qs(request.content.decode())
            assert submitted["StartMonth"] == ["Apr"] and submitted["EndYear"] == [
                "2040"
            ]
            assert submitted["Keywords"] == ["EP400412a"]
            return httpx.Response(200, text=atel_index())
        identifier = request.url.params["read"]
        minute = 31 if identifier == "101" else 32
        return httpx.Response(
            200,
            text=(
                f'<h1 class="title">EP400412A: Synthetic ATel</h1>'
                f"<p>ATel #{identifier}; Synthetic Team on 12 Apr 2040; 15:{minute} UT</p>"
                "<p>Follow-up started at 2040-04-12 15:00:00 (UTC). Unlabeled 4 sigma.</p>"
                '<div id="related">Detected at 2040-04-12 15:29:00 (UTC)</div>'
            ),
        )

    async def check():
        async with ATelProvider(
            POLICY, transport=httpx.MockTransport(transport)
        ) as atel:
            # An out-of-window index hit must not consume the detail budget.
            atel.limit = 1
            lookup = await EPAlertLookupService(atel=atel).lookup(
                EPAlertLookup(name="EP400412a", window=WINDOW, sources=("atel",))
            )
            result = lookup.sources[0]
            assert result.status == "ok" and result.items
            assert [row.publication_id for row in result.items] == ["101"]
            row = result.items[0]
            assert (
                row.position is None
                and row.significance is None
                and row.trigger_epoch is None
            )
            assert row.issued_epoch and row.issued_epoch.value == STAMP.isoformat()

    asyncio.run(check())


def test_atel_denied_details_keep_index_metadata_and_stop_detail_requests():
    requests = []

    def transport(request):
        requests.append(request.method)
        return (
            httpx.Response(200, text=atel_index())
            if request.method == "POST"
            else (
                httpx.Response(
                    200, text="<title>The Astronomer's Telegram: We're Sorry!</title>"
                )
            )
        )

    async def check():
        async with ATelProvider(
            POLICY, transport=httpx.MockTransport(transport)
        ) as atel:
            service = EPAlertLookupService(atel=atel)
            result = (
                await service.lookup(EPAlertLookup(name="EP400412a", sources=("atel",)))
            ).sources[0]
            assert result.status == "partial" and result.items
            assert len(result.items) == 2
            for row in result.items:
                assert row.position is None and row.trigger_epoch is None
                assert (
                    row.provenance
                    and row.provenance.field_locator == "Telegram search index row"
                )
            assert requests == ["POST", "GET"]

    asyncio.run(check())


@pytest.mark.parametrize("direct", [False, True])
def test_atelparser_details_validate_publication(monkeypatch, direct):
    requests = []

    def transport(request):
        requests.append(request.method)
        return httpx.Response(200, text=atel_index())

    async def communicate():
        body = (
            '<h1 class="title">EP400412A: Synthetic ATel</h1>'
            "<p>ATel #101; Synthetic Team on 12 Apr 2040; 15:31 UT</p>"
            "<p>Detected at 2040-04-12 15:29:00 (UTC).</p>"
        )
        return json.dumps(
            {"status": 200, "retry_after": None, "body": base64.b64encode(body.encode()).decode()}
        ).encode(), None

    async def start(*args, **kwargs):
        assert args[0] == "synthetic-python"
        assert args[-2] == "101"
        assert "EP_TDIC_TOKEN" not in kwargs["env"]
        return SimpleNamespace(communicate=communicate, returncode=0)

    async def check():
        monkeypatch.setenv("EP_TDIC_TOKEN", "synthetic-token")
        monkeypatch.setattr("ep_mcp.adapters.atel.asyncio.create_subprocess_exec", start)
        async with ATelProvider(
            POLICY,
            transport=httpx.MockTransport(transport),
            atelparser_python=Path("synthetic-python"),
        ) as atel:
            args = {"atel_publication_id": 101} if direct else {"sources": ["atel"]}
            query = EPAlertLookup.model_validate({**args, "name": "EP400412a", "window": WINDOW})
            result = await EPAlertLookupService(atel=atel).lookup(query)
        (source,) = result.sources
        assert source.status == "ok" and source.items
        (publication,) = source.items
        assert publication.trigger_epoch.value == "2040-04-12T15:29:00Z"
        assert publication.provenance.extraction_method == "atelParser 1.0.2 via bounded HTTPS"
        assert requests == ([] if direct else ["POST"])

    asyncio.run(check())


@pytest.mark.parametrize(
    ("status", "headers", "pause"),
    [(200, {}, 300), (403, {}, 300), (429, {"Retry-After": "600"}, 600)],
)
def test_atel_access_restriction_pauses_concurrent_queries(
    status, headers, pause, monkeypatch
):
    now = 0.0
    monkeypatch.setattr("ep_mcp.adapters.atel.monotonic", lambda: now)
    requests = []

    async def transport(request):
        requests.append(request)
        await asyncio.sleep(0)
        if len(requests) == 1:
            return httpx.Response(
                status,
                headers=headers,
                text=(
                    "<title>The Astronomer's Telegram: \n We're Sorry!</title>"
                    "<p>Contact the editor with the requesting IP address (192.0.2.1).</p>"
                ),
            )
        return httpx.Response(200, text="0 Selected of 1000 Telegrams")

    async def check():
        nonlocal now
        async with ATelProvider(
            POLICY, transport=httpx.MockTransport(transport)
        ) as atel:
            atel.http.clock = lambda: now
            denied, queued = await asyncio.gather(
                atel.search_events(None, name="EP400412a"),
                atel.search_events(None, name="EP400412b"),
            )
            assert denied.outcome.status == queued.outcome.status == "unavailable"
            assert denied.outcome.retryable is False
            assert "192.0.2.1" not in denied.model_dump_json()
            assert "paused" in queued.outcome.detail
            now = pause - 1
            assert (await atel.search_events(None, name="EP400412c")).outcome.status == (
                "unavailable"
            )
            assert len(requests) == 1
            now = pause
            assert (await atel.search_events(None, name="EP400412c")).outcome.status == (
                "empty"
            )
            assert len(requests) == 2

    asyncio.run(check())


@pytest.mark.parametrize(
    "reply,status",
    [
        ("0 Selected of 1000 Telegrams", "empty"),
        ("2 Selected of 1000 Telegrams <td class='num'>101</td>", "unavailable"),
    ],
)
def test_atel_empty_and_bad_index_are_distinct(reply, status):
    async def check():
        async with ATelProvider(
            POLICY,
            transport=httpx.MockTransport(lambda _: httpx.Response(200, text=reply)),
        ) as atel:
            lookup = await EPAlertLookupService(atel=atel).lookup(
                EPAlertLookup(name="EP400412a", sources=("atel",))
            )
            assert lookup.sources[0].status == status
            assert lookup.sources[0].items == (() if status == "empty" else None)

    asyncio.run(check())


def test_lookup_schema_accepts_numeric_ids_and_requires_a_selector():
    schema = Draft202012Validator(EPAlertLookup.model_json_schema())
    schema.validate({"id": 123})
    schema.validate({"obs_id": "06800000001"})
    schema.validate({"atel_publication_id": 16584})
    assert EPAlertLookup(atel_publication_id=16584).sources == ("atel",)
    assert not schema.is_valid({"atel_publication_id": 0})
    assert not schema.is_valid({})
    with pytest.raises(ValidationError):
        EPAlertLookup.model_validate({"sources": ["gcn"]})


def test_registered_lookup_returns_typed_sources_without_network():
    async def check():
        config = parse_config(["--ep-mode", "fixture", "--archive-mode", "fixture"])
        async with open_server(config) as server:
            listed = await server.request_handlers[types.ListToolsRequest](
                types.ListToolsRequest()
            )
            tool = next(
                tool for tool in listed.root.tools if tool.name == "get_ep_alerts"
            )
            arguments = {"id": 123, "sources": ["gcn", "ep_fxt"]}
            Draft202012Validator(tool.inputSchema).validate(arguments)
            response = await server.request_handlers[types.CallToolRequest](
                types.CallToolRequest(
                    params=types.CallToolRequestParams(
                        name=tool.name, arguments=arguments
                    )
                )
            )
            body = response.root.structuredContent
            Draft202012Validator(tool.outputSchema).validate(body)
            assert body["status"] == "unavailable"
            assert [
                (source["source"], source["status"], source["items"])
                for source in body["result"]["sources"]
            ] == [("gcn", "unavailable", None), ("ep_fxt", "unsupported", None)]

    asyncio.run(check())
