"""Exercise the public alert tool using the documented WXT candidate export."""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta, timezone
from html import escape
from itertools import combinations
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest
from jsonschema import Draft202012Validator
from mcp import types

from ep_mcp.adapters.atel import ATelProvider
from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.config import parse_config
from ep_mcp.server import open_server

EXAMPLE = Path(__file__).resolve().parents[2] / "docs/examples/candidates.json"
RECORDS = json.loads(EXAMPLE.read_text(encoding="utf-8"))["records"]
NAME = RECORDS[0]["simbad_name"]
CANDIDATE_ID = RECORDS[0]["id"]
STAMP = datetime.fromisoformat(RECORDS[0]["obs_time"]).replace(tzinfo=UTC, second=0)
WINDOW = {"start": STAMP.isoformat(), "end": STAMP.isoformat()}
ATEL = 101
OBS_ID = "06800000001"
POLICY = HttpPolicy(interval_seconds=0, retries=0)


async def lookup(server, arguments=None):
    call = server.request_handlers[types.CallToolRequest]
    result = await call(
        types.CallToolRequest(
            params=types.CallToolRequestParams(name="get_ep_alerts", arguments=arguments)
        )
    )
    return result.root


def install_mock_archives(monkeypatch):
    """Use synthetic reports containing example selectors and labeled fictional IDs."""
    calls = []
    heading = f"{NAME}: synthetic report"
    body = f"ObsID: {OBS_ID}; SO ID: 42; EP candidate ID: {CANDIDATE_ID}."
    stamp = STAMP.strftime("%d %b %Y; %H:%M UT")

    def gcn(request):
        calls.append(request)
        if request.url.path == "/circulars":
            page = int(request.url.params["page"])
            next_link = ""
            if page == 1:
                query = urlencode(dict(request.url.params, page="2"))
                next_link = f'<a aria-label="Next page" href="/circulars?{escape(query)}"></a>'
            index = (
                '<script>window.__remixContext = {"state":{"loaderData":'
                '{"routes/circulars._archive._index":{"totalItems":2}}}};</script>'
            )
            return httpx.Response(
                200, text=f'{index}<a href="/circulars/{900 + page}">Synthetic</a>{next_link}'
            )
        return httpx.Response(
            200,
            json={
                "circularId": int(request.url.path.rsplit("/", 1)[-1].split(".")[0]),
                "subject": heading,
                "body": body,
                "createdOn": int(STAMP.timestamp() * 1000),
            },
        )

    def atel(request):
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                text=(
                    "1 Selected of 1000 Telegrams <table><tr>"
                    f'<td class="num">{ATEL}</td><td class="title">{heading}</td>'
                    f'<td class="author">Synthetic <em>{stamp}</em></td></tr></table>'
                ),
            )
        if request.url.params["read"] != str(ATEL):
            return httpx.Response(404)
        return httpx.Response(
            200,
            text=f'<h1 class="title">{heading}</h1><p>ATel #{ATEL}; Synthetic on {stamp}</p>{body}',
        )

    monkeypatch.setattr(
        "ep_mcp.server.GcnProvider",
        lambda **_: GcnProvider(limit=1, policy=POLICY, transport=httpx.MockTransport(gcn)),
    )
    monkeypatch.setattr(
        "ep_mcp.server.ATelProvider",
        lambda *_, **__: ATelProvider(POLICY, transport=httpx.MockTransport(atel)),
    )
    return calls


def test_get_ep_alerts_valid_selectors_and_continuations(monkeypatch):
    calls = install_mock_archives(monkeypatch)

    async def check():
        async with open_server(parse_config(["--ep-alerts-live"])) as server:
            tools = await server.request_handlers[types.ListToolsRequest](types.ListToolsRequest())
            definition = next(tool for tool in tools.root.tools if tool.name == "get_ep_alerts")
            input_schema = Draft202012Validator(definition.inputSchema)
            output_schema = Draft202012Validator(definition.outputSchema)

            async def run(args, status):
                input_schema.validate(args)
                response = await lookup(server, args)
                output_schema.validate(response.structuredContent)
                assert response.structuredContent["status"] == status, args
                return response.structuredContent["result"]["sources"]

            for selector in (
                {"name": NAME.lower()},
                {"id": CANDIDATE_ID},
                {"id": int(CANDIDATE_ID)},
                {"so_id": 42},
                {"so_id": "42"},
                {"obs_id": OBS_ID},
                {"window": WINDOW},
                {"name": NAME, "id": CANDIDATE_ID, "so_id": 42, "obs_id": OBS_ID, "window": WINDOW},
            ):
                gcn, atel = await run(selector, "partial")
                assert gcn["items"][0]["publication_id"] == "901"
                assert atel["items"][0]["publication_id"] == str(ATEL)
                assert atel["items"][0]["obs_id"] == OBS_ID

            calls.clear()
            (atel,) = await run({"atel_publication_id": ATEL, "window": WINDOW}, "ok")
            assert atel["items"][0]["publication_id"] == str(ATEL)
            assert [request.method for request in calls] == ["GET"]
            await run({"atel_publication_id": ATEL, "name": RECORDS[1]["simbad_name"]}, "empty")
            await run({"name": NAME, "id": RECORDS[1]["id"], "sources": ["atel"]}, "empty")
            await run({"atel_publication_id": ATEL + 1}, "unavailable")
            following_minute = (STAMP + timedelta(minutes=1)).isoformat()
            await run({"atel_publication_id": ATEL, "window": {
                "start": following_minute, "end": following_minute,
            }}, "empty")
            await run({
                "atel_publication_id": ATEL, "name": NAME, "sources": ["atel", "gcn"],
            }, "partial")
            source_options = ("gcn", "atel", "ep_fxt")
            for size in range(1, len(source_options) + 1):
                for sources in combinations(source_options, size):
                    top_status = {
                        ("atel",): "ok", ("ep_fxt",): "unavailable",
                    }.get(sources, "partial")
                    result = await run({"name": NAME, "sources": list(sources)}, top_status)
                    assert [row["source"] for row in result] == list(sources)
                    assert [row["status"] for row in result] == [
                        {"gcn": "partial", "atel": "ok", "ep_fxt": "unsupported"}[source]
                        for source in sources
                    ]
            result = await run({"name": NAME, "gcn_cursor": "invalid"}, "partial")
            assert [row["status"] for row in result] == ["invalid_input", "ok"]

            offset = STAMP.astimezone(timezone(timedelta(hours=8))).isoformat()
            (first,) = await run(
                {"name": NAME, "window": WINDOW, "sources": ["gcn"]}, "partial"
            )
            continuation = {
                "name": NAME, "window": {"start": offset, "end": offset},
                "sources": ["gcn"], "gcn_cursor": first["next_cursor"],
            }
            (second,) = await run(continuation, "ok")
            assert second["next_cursor"] is None and second["items"][0]["publication_id"] == "902"
            calls.clear()
            await run({**continuation, "name": RECORDS[1]["simbad_name"]}, "invalid_input")
            await run({**continuation, "gcn_cursor": "invalid"}, "invalid_input")
            assert calls == []

    asyncio.run(check())


def test_get_ep_alerts_invalid_inputs_do_not_query_archives(monkeypatch):
    calls = install_mock_archives(monkeypatch)
    invalid_cases = [
        None, {}, {"sources": ["gcn"]}, {"name": None, "window": None},
        *({"name": value} for value in ("", " ", f" {NAME}", f"{NAME}\nX", f"{NAME}\0", "x" * 121, 123)),
        *({"id": value} for value in ("", "bad-id", -1, 1.5, True, "1" * 121)),
        *({"so_id": value} for value in ("", {}, False)),
        *({"obs_id": value} for value in (6800000001, "6800000001", "068000000011", "0680000000a")),
        *({"atel_publication_id": value} for value in (-1, 0, 1_000_000_000, "101", True)),
        *({"window": value} for value in (
            {}, {"start": WINDOW["start"]}, {"end": WINDOW["end"]}, [],
            {"start": "2026-11-18T09:04:00", "end": WINDOW["end"]},
            {"start": WINDOW["start"], "end": "2026-11-18T09:03:59Z"},
            {"start": "2026-11-31T09:04:00Z", "end": WINDOW["end"]},
            {**WINDOW, "timezone": "UTC"}, {**WINDOW, "start": 1_000_000},
            {**WINDOW, "start": "0001-01-01T00:00:00+01:00"},
            {**WINDOW, "end": "9999-12-31T23:59:59-01:00"},
        )),
        *({"name": NAME, "sources": value} for value in (
            [], ["gcn", "gcn"], ["other"], ["gcn", "atel", "ep_fxt", "gcn"], "atel", None,
        )),
        {"atel_publication_id": ATEL, "sources": ["gcn"]},
        {"atel_publication_id": ATEL, "sources": ["atel", "gcn"]},
        {"name": NAME, "sources": ["atel"], "gcn_cursor": "x"},
        {"name": NAME, "gcn_cursor": "x" * 101},
        {"name": NAME, "gcn_cursor": 2},
        {"name": NAME, "unknown": "value"},
    ]

    async def check():
        async with open_server(parse_config(["--ep-alerts-live"])) as server:
            for arguments in invalid_cases:
                response = await lookup(server, arguments)
                assert response.isError, arguments
                assert response.structuredContent["status"] == "invalid_input", arguments
                assert response.structuredContent["result"] is None
                assert response.structuredContent["warnings"]
        assert not calls

    asyncio.run(check())


@pytest.mark.skipif(
    os.getenv("EP_CANDIDATE_ALERT_VERIFY_LIVE") != "1",
    reason="requires opt-in queries to the public alert archives",
)
def test_candidate_names_and_ids_live():
    async def check():
        async with open_server(parse_config(["--ep-alerts-live"])) as server:
            for record in RECORDS:
                observed = datetime.fromisoformat(record["obs_time"]).replace(tzinfo=UTC)
                window = {
                    "start": (observed - timedelta(days=1)).isoformat(),
                    "end": (observed + timedelta(days=1)).isoformat(),
                }
                for field, value in (("name", record["simbad_name"]), ("id", record["id"])):
                    response = await lookup(server, {field: value, "window": window})
                    assert not response.isError
                    for source in response.structuredContent["result"]["sources"]:
                        items = source["items"]
                        print(field, value, source["source"], source["status"],
                              [row["publication_id"] for row in items or ()], source["detail"])
                        if source["status"] == "unavailable":
                            assert items is None and source["detail"]
                        else:
                            assert source["status"] in {"ok", "empty", "partial"}
                            for item in items:
                                issued = datetime.fromisoformat(item["issued_epoch"]["value"])
                                assert abs(issued - observed) <= timedelta(days=1)

    asyncio.run(check())
