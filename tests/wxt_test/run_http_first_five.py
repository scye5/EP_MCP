"""Check five real WXT records on an authorized remote Streamable HTTP server.

Set EP_MCP_URL and EP_HTTP_ACCESS_TOKEN, plus EP_SCOW_COOKIE with --scow for SCOW.
The server must resolve the same IDs and use live archives. Only IDs are sent.
Exit 1 indicates failed checks, 2 incomplete evidence, 0 checks completed.
Review the saved reports before drawing scientific conclusions.
"""

import argparse
import asyncio
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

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


async def read_detail(session: ClientSession, body: Json, path: Path) -> Json:
    """Read the complete resource within the originating MCP session."""
    if not body.get("details"):
        return {}
    reply = await session.read_resource(AnyUrl(body["details"]["uri"]))
    if len(reply.contents) != 1 or not hasattr(reply.contents[0], "text"):
        raise CheckError("Expected one JSON resource")
    raw = reply.contents[0].text.encode("utf-8")
    summary = body.get("result") or {}
    digest = summary.get("report_sha256") or summary.get("dossier_sha256")
    if digest and hashlib.sha256(raw).hexdigest() != digest:
        raise CheckError("Resource checksum mismatch")
    detail = json.loads(raw)
    path.write_bytes(raw)
    return detail


async def run(url: str, headers: dict[str, str], rows: list[Json], output: Path,
              *, live_ep: bool = False, direct: bool = False) -> int:
    failed = False
    incomplete = direct
    async with (
        httpx.AsyncClient(
            headers=headers, trust_env=False, follow_redirects=False, timeout=300
        ) as http,
        streamable_http_client(url, http_client=http) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        async with asyncio.timeout(90):
            await session.initialize()
            tools = {} if direct else {
                tool.name: tool for tool in (await session.list_tools()).tools
            }

        async def call(name: str, arguments: Json) -> types.CallToolResult:
            if not direct:
                return await session.call_tool(name, arguments)
            params = types.CallToolRequestParams(name=name, arguments=arguments)
            return await session.send_request(
                types.ClientRequest(types.CallToolRequest(params=params)), types.CallToolResult
            )

        if not direct and not set(TOOLS).issubset(tools):
            raise CheckError("Required EP tools unavailable")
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
            for row in rows:
                for name in TOOLS:
                    start = time.monotonic()
                    entry: Json = {"id": row["id"], "tool": name, "discovery_skipped": direct}
                    try:
                        async with asyncio.timeout(360):
                            reply = await call(
                                name, {"candidate_id": str(row["id"])}
                            )
                            body = reply.structuredContent
                            if reply.isError or not body:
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
                            detail = await read_detail(session, body, path)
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
    token = os.getenv("EP_HTTP_ACCESS_TOKEN")
    if not token:
        parser.error("Set EP_HTTP_ACCESS_TOKEN")
    headers = {"X-EP-MCP-Access-Token": token}
    if args.scow:
        cookie = os.getenv("EP_SCOW_COOKIE")
        if not cookie:
            parser.error("Set EP_SCOW_COOKIE for --scow")
        headers["Cookie"] = cookie
    rows = first_five(args.export)
    args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
    try:
        return asyncio.run(run(str(url), headers, rows, args.output, live_ep=args.live_ep,
                               direct=args.direct))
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
