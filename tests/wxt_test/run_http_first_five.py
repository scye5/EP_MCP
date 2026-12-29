"""Check five real WXT records on an authorized remote Streamable HTTP server.

Use --anonymous to send the first five normalized observations over HTTPS without credentials.
For ID lookup set EP_MCP_URL and EP_HTTP_ACCESS_TOKEN, plus EP_SCOW_COOKIE with --scow for SCOW.
ID mode sends only IDs. Both modes require live archives.
Exit 1 indicates failed checks, 2 incomplete evidence, 0 checks completed.
Review the saved reports before drawing scientific conclusions.
"""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import time
import zlib
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import AnyUrl

HERE = Path(__file__).resolve().parent
TOOLS = ("get_ep_candidate", "validate_ep_measurements", "vet_ep_candidate")
Json = dict[str, Any]


class CheckError(ValueError):
    """Safe diagnostic without server text or credentials."""


def first_five(export: Path) -> list[Json]:
    data = json.loads(export.read_text(encoding="utf-8-sig"))
    context = data["context"]
    if context["synthetic"] is not False or context["instrument"] != "WXT":
        raise CheckError("Expected a real WXT export")
    rows = data["records"][:5]
    ids = [str(row["id"]) for row in rows]
    if len(set(ids)) != 5 or not all(i.isdecimal() for i in ids):
        raise CheckError("Expected five distinct numeric EP IDs")
    return rows


def check_observation(row: Json, obs: Json) -> None:
    for key in ("id", "obs_id", "source_id"):
        if str(obs["identity"][key]) != str(row[key]):
            raise CheckError(f"Identity mismatch: {key}")
    provenance = obs["provenance"]
    detail = provenance["context"]["serializer"] == "TDICSourceObservation"
    if detail:
        native = provenance["payload"]
        if (str(native["so_id"]) != str(row["id"]) or obs["pipeline"]["detnam"] != row["detnam"]
                or obs["identity"]["index_in_det"] != int(row["index_in_det"])
                or native["obs_start"].removesuffix("Z") != row["obs_time"].removesuffix("Z")):
            raise CheckError("SO detail does not match the exported detection")
    for key in ("ra", "dec"):
        value = obs["localization"][key]
        if (round(value, 3) if detail else value) != float(row[key]):
            raise CheckError(f"Position mismatch: {key}")
    flux = obs["photometry"]["flux"]
    if (float(format(flux, ".2e")) if detail else flux) != float(row["flux"]):
        raise CheckError("Flux mismatch")
    if (
        provenance["context"]["synthetic"] is not False
        or provenance["quarantined"]
        or not provenance["context"]["release"]
        or not provenance["evidence_id"]
    ):
        raise CheckError("Invalid observation provenance or quarantined record")


def check_result(row: Json, name: str, body: Json, detail: Json) -> list[str]:
    """Return evidence gaps separately from inconsistent scientific results."""
    result = body.get("result") or detail
    if name == "get_ep_candidate":
        if body["status"] != "ok":
            raise CheckError("Candidate unavailable on remote server")
        check_observation(row, result)
        return []
    if body["status"] not in ("ok", "partial") or not detail:
        raise CheckError("Missing scientific report")
    if name == "validate_ep_measurements":
        if (
            detail["candidate_id"] != str(row["id"])
            or detail["synthetic"] is not False
            or result["candidate_id"] != detail["candidate_id"]
            or result["outcome"] != detail["outcome"]
            or not detail["findings"]
        ):
            raise CheckError("Measurement report mismatch")
        if detail["outcome"] == "inconsistent":
            raise CheckError("Inconsistent measurements")
        return []

    association = detail["association"]
    check_observation(row, association["observation"])
    if body.get("result") and (
        result["candidate"]["identity"]["id"] != str(row["id"])
        or result["candidate"]["synthetic"] is not False
        or result["counterpart_count"] != len(association["alternatives"])
        or result["triage"] != detail["triage"]
        or result["policy"] != detail["policy"]
    ):
        raise CheckError("Dossier and summary disagree")
    providers = set()
    gaps = []
    for query in body["provider_outcomes"]:
        outcome = query["outcome"]
        provider = outcome["provider"]
        providers.add(provider)
        if (
            not query["query_complete"]
            or query["truncated"]
            or outcome["status"] not in ("ok", "empty", "nondetection")
        ):
            gaps.append(f"{provider}: {outcome['status']}")
    required = {"SIMBAD", "NED", "GCN Circulars", "ROSAT", "eROSITA", "HiLIGT"}
    gaps.extend(f"missing {provider}" for provider in sorted(required - providers))
    if body["status"] == "partial" or detail["triage"] == "incomplete_search":
        gaps.append("incomplete vetting")
    return gaps


async def read_detail(
    session: ClientSession, body: Json, path: Path,
    *, read_resource: Callable[[AnyUrl], Awaitable[types.ReadResourceResult]] | None = None,
) -> Json:
    """Read the complete resource within the originating MCP session."""
    reference = body.get("details")
    if not reference:
        return {}
    summary = body.get("result") or {}
    digest = summary.get("report_sha256") or summary.get("dossier_sha256")

    async def read_text(uri: str) -> str:
        reply = await (read_resource or session.read_resource)(AnyUrl(uri))
        if len(reply.contents) != 1 or not hasattr(reply.contents[0], "text"):
            raise CheckError("Expected one JSON resource")
        return reply.contents[0].text

    uri = reference["uri"]
    page_count = reference.get("page_count", 1)
    chunk_count = reference.get("chunk_count")
    if page_count > 16 and chunk_count and reference.get("first_chunk_uri") == uri + "/chunks/1":
        async def read_chunk(index: int) -> tuple[bytes, str]:
            item = json.loads(await read_text(f"{uri}/chunks/{index}"))
            next_uri = f"{uri}/chunks/{index + 1}" if index < chunk_count else None
            if (
                item.get("snapshot_id") != reference["snapshot_id"]
                or item.get("chunk") != index
                or item.get("chunk_count") != chunk_count
                or item.get("next_uri") != next_uri
                or item.get("encoding") != "zlib+base64"
                or not isinstance(item.get("data"), str)
                or not isinstance(item.get("compressed_sha256"), str)
            ):
                raise CheckError("Resource chunk metadata mismatch")
            return base64.b64decode(item["data"], validate=True), item["compressed_sha256"]

        encoded = bytearray()
        compressed_digest = None
        for start in range(1, chunk_count + 1, 4):
            for chunk, chunk_digest in await asyncio.gather(
                *(read_chunk(index) for index in range(start, min(start + 4, chunk_count + 1)))
            ):
                if compressed_digest and compressed_digest != chunk_digest:
                    raise CheckError("Resource chunk checksum mismatch")
                compressed_digest = chunk_digest
                encoded.extend(chunk)
        if hashlib.sha256(encoded).hexdigest() != compressed_digest:
            raise CheckError("Compressed resource checksum mismatch")
        inflater = zlib.decompressobj()
        budget = 64 * 1024 * 1024
        raw = inflater.decompress(encoded, budget + 1)
        if len(raw) > budget or not inflater.eof or inflater.unused_data:
            raise CheckError("Invalid or oversized compressed resource")
    elif page_count > 16 and reference.get("first_page_uri") == uri + "/pages/1":
        # Keep individual responses small while checking the same complete
        # dossier as a whole-resource read. Limit parallel requests per session.
        async def read_page(page: int) -> tuple[str, str]:
            item = json.loads(await read_text(f"{uri}/pages/{page}"))
            next_uri = f"{uri}/pages/{page + 1}" if page < page_count else None
            if (
                item.get("snapshot_id") != reference["snapshot_id"]
                or item.get("page") != page
                or item.get("page_count") != page_count
                or item.get("next_uri") != next_uri
                or not isinstance(item.get("text"), str)
                or not isinstance(item.get("sha256"), str)
            ):
                raise CheckError("Resource page metadata mismatch")
            return item["text"], item["sha256"]

        parts: list[str] = []
        for start in range(1, page_count + 1, 4):
            for text, page_digest in await asyncio.gather(
                *(read_page(page) for page in range(start, min(start + 4, page_count + 1)))
            ):
                if digest and digest != page_digest:
                    raise CheckError("Resource page checksum mismatch")
                digest = page_digest
                parts.append(text)
        raw = "".join(parts).encode("utf-8")
    else:
        raw = (await read_text(uri)).encode("utf-8")
    if digest and hashlib.sha256(raw).hexdigest() != digest:
        raise CheckError("Resource checksum mismatch")
    detail = json.loads(raw)
    path.write_bytes(raw)
    return detail


async def read_rpc(
    http: httpx.AsyncClient, url: str, session_id: str, protocol: str,
    method: str, params: Json,
) -> Json:
    """Retry only read-only discovery and resource requests with incomplete transport."""
    if method not in {"tools/list", "resources/read"}:
        raise ValueError("Retried MCP request must be an archive read or discovery")
    request_headers = {
        "Mcp-Session-Id": session_id,
        "MCP-Protocol-Version": protocol,
        "Accept": "application/json, text/event-stream",
    }
    for attempt in range(3):
        request_id = uuid4().hex
        try:
            async with asyncio.timeout(22):
                reply = await http.post(url, headers=request_headers, json={
                    "jsonrpc": "2.0", "id": request_id, "method": method, "params": params,
                })
        except (TimeoutError, httpx.TransportError) as exc:
            if attempt == 2:
                raise CheckError(f"{method} transport did not complete after 3 attempts") from exc
            continue
        reply.raise_for_status()
        response = types.JSONRPCResponse.model_validate(reply.json())
        if response.id != request_id:
            raise CheckError(f"{method} returned a mismatched request ID")
        return response.result
    raise AssertionError("bounded retry exhausted")


async def run(url: str, headers: dict[str, str], rows: list[Json], output: Path,
              *, live_ep: bool = False, direct: bool = False,
              observations: list[Json] | None = None) -> int:
    required = TOOLS if observations is None else TOOLS[1:]
    failed = False
    incomplete = direct
    async with (
        httpx.AsyncClient(
            headers=headers,
            trust_env=False,
            follow_redirects=False,
            timeout=300,
            # A slow public response can finish arriving after the peer's idle
            # keep-alive interval. Use a fresh connection for each HTTP request
            # while retaining the same MCP session and its result resources.
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as http,
        streamable_http_client(url, http_client=http) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        async with asyncio.timeout(90):
            initialized = await session.initialize()
            await session.send_ping()
            session_id = streams[2]()
            if not session_id:
                raise CheckError("MCP did not open a stateful session")
            protocol = initialized.protocolVersion
            tools: dict[str, types.Tool] = {}
            if not direct:
                params: Json = {"_meta": {"bao.ac.cn/ep-tool-pages": True}}
                while True:
                    listing = types.ListToolsResult.model_validate(
                        await read_rpc(http, url, session_id, protocol, "tools/list", params)
                    )
                    tools.update((tool.name, tool) for tool in listing.tools)
                    if not listing.nextCursor:
                        break
                    params = {"cursor": listing.nextCursor}

        async def read_resource(uri: AnyUrl) -> types.ReadResourceResult:
            return types.ReadResourceResult.model_validate(
                await read_rpc(http, url, session_id, protocol, "resources/read", {"uri": str(uri)})
            )

        async def call(name: str, arguments: Json) -> types.CallToolResult:
            if not direct and observations is None:
                return await session.call_tool(name, arguments)
            params = types.CallToolRequestParams(name=name, arguments=arguments)
            return await session.send_request(
                types.ClientRequest(types.CallToolRequest(params=params)), types.CallToolResult
            )

        if not direct and not set(required).issubset(tools):
            raise CheckError("Required EP tools unavailable")
        if observations is not None:
            if "get_ep_candidate" in tools:
                raise CheckError("Unexpected protected candidate lookup in anonymous listing")
            print("Anonymous initialization and discovery:", len(tools), "tools", flush=True)
        if live_ep:
            if not direct and "set_runtime_config" not in tools:
                raise CheckError("Session mode switching unavailable")
            # This is a new connection with no science calls. Never discard results.
            settings: Json = {"ep_mode": "live", "archive_mode": "live", "clear_cache": False}
            start_time, end_time = os.getenv("EP_LIVE_START_TIME"), os.getenv("EP_LIVE_END_TIME")
            if start_time or end_time:
                if not (start_time and end_time):
                    raise CheckError("Supply both EP_LIVE_START_TIME and EP_LIVE_END_TIME")
                settings["window"] = {"start": start_time, "end": end_time}
            async with asyncio.timeout(90):
                switch = await call("set_runtime_config", settings)
            state = switch.structuredContent or {}
            if (switch.isError or state.get("status") not in ("ok", "unchanged")
                    or state.get("ep_mode") != "live" or state.get("archive_mode") != "live"
                    or state.get("live_snapshot") is not True):
                raise CheckError("Live EP unavailable. Check TDIC permissions and authorized UTC window")
        with (output / "results.jsonl").open("x", encoding="utf-8") as report:
            for index, row in enumerate(rows):
                arguments = ({"candidate_id": str(row["id"])} if observations is None
                             else {"observation": observations[index]})
                for name in required:
                    start = time.monotonic()
                    entry: Json = {"id": row["id"], "tool": name, "discovery_skipped": direct}
                    try:
                        async with asyncio.timeout(360):
                            reply = await call(name, arguments)
                            body = reply.structuredContent
                            if reply.isError or not body:
                                if observations is not None:
                                    entry["status"] = (body or {}).get("status")
                                    entry["diagnostics"] = (body or {}).get("warnings") or [
                                        item.text[:512] for item in reply.content if item.type == "text"
                                    ]
                                raise CheckError("MCP tool error")
                            if not direct and (schema := tools[name].outputSchema):
                                Draft202012Validator(schema).validate(body)
                            if (
                                body["synthetic"] is not False
                                or body["ep_mode"] not in ("offline", "live")
                                or (live_ep and body["ep_mode"] != "live")
                                or body["archive_mode"] != "live"
                            ):
                                raise CheckError(
                                    "Require real EP records and live archives"
                                )
                            entry.update(body)
                            path = output / f"{row['id']}-{name}.json"
                            detail = await read_detail(session, body, path, read_resource=read_resource)
                            gaps = check_result(row, name, body, detail)
                            if direct:
                                gaps.append("Tool discovery and output schema verification skipped")
                            incomplete |= bool(gaps)
                            entry.update(
                                check="incomplete" if gaps else "ok", gaps=gaps
                            )
                    except Exception as exc:
                        failed = True
                        entry.update(
                            check="failed",
                            error=str(exc)
                            if isinstance(exc, CheckError)
                            else type(exc).__name__,
                        )
                    entry["seconds"] = round(time.monotonic() - start, 3)
                    print(
                        json.dumps(entry, ensure_ascii=False), file=report, flush=True
                    )
                    print(
                        row["id"],
                        name,
                        entry["check"],
                        entry.get("error", ""),
                        flush=True,
                    )
                    if name == TOOLS[0] and entry["check"] == "failed":
                        break
    return 1 if failed else 2 if incomplete else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("EP_MCP_URL"))
    parser.add_argument("--anonymous", action="store_true",
                        help="Send five real observations to public tools without credentials")
    parser.add_argument("--direct", action="store_true",
                        help="Diagnose tools/list transfer failures. Skip discovery and schema checks, always report incomplete or failed.")
    parser.add_argument("--live-ep", action="store_true",
                        help="Require live EP in this new session. Preserve its initial cache.")
    parser.add_argument(
        "--scow",
        action="store_true",
        help="Send EP_SCOW_COOKIE to this authorized SCOW URL",
    )
    parser.add_argument("--export", type=Path, default=HERE / "candidates.json")
    parser.add_argument(
        "--output", type=Path, required=True, help="New private run directory"
    )
    args = parser.parse_args()
    url = httpx.URL(args.url or "")
    if (
        url.scheme != "https"
        or not url.host
        or url.userinfo
        or url.query
        or url.fragment
    ):
        parser.error(
            "Supply an authorized HTTPS MCP URL without credentials, query or fragment"
        )
    observations = None
    headers = {}
    if args.anonymous:
        if args.scow or args.live_ep or args.direct:
            parser.error("--anonymous requires public discovery without --live-ep, --direct or --scow")
        from importlib.resources import files
        from itertools import islice

        from ep_mcp.adapters.ep import OfflineEPProvider
        from ep_mcp.services.metadata import MetadataResolver

        resolver = MetadataResolver(files("ep_mcp.services").joinpath("data/scientific_defaults.yaml"))
        provider = OfflineEPProvider(args.export, resolver)
        # The deployed strict parser rejects product-level retrieved_at strings.
        # Keep the full observation provenance and product identifiers/URLs.
        observations = [
            obs.model_dump(mode="json", exclude={"products": {"__all__": {"provenance"}}})
            for obs in islice(provider.list_candidates(), 5)
        ]
    else:
        token = os.getenv("EP_HTTP_ACCESS_TOKEN")
        if not token:
            parser.error("Set EP_HTTP_ACCESS_TOKEN")
        headers["X-EP-MCP-Access-Token"] = token
    if args.scow:
        cookie = os.getenv("EP_SCOW_COOKIE")
        if not cookie:
            parser.error("Set EP_SCOW_COOKIE for --scow")
        headers["Cookie"] = cookie
    rows = first_five(args.export)
    if observations is not None:
        for row, obs in zip(rows, observations, strict=True):
            check_observation(row, obs)
    args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
    try:
        return asyncio.run(run(str(url), headers, rows, args.output, live_ep=args.live_ep,
                               direct=args.direct, observations=observations))
    except Exception as exc:
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        reason = type(exc).__name__
        if isinstance(exc, httpx.HTTPStatusError):
            reason = f"HTTP {exc.response.status_code}"
        elif isinstance(exc, CheckError):
            reason = str(exc)
        parser.exit(
            1,
            f"MCP session failed ({reason}). Check URL, credentials and tools.\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
