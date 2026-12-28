"""Replay the WXT cases over MCP stdio and save every tool/resource reply."""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from time import perf_counter
from typing import Any, TextIO

from jsonschema import Draft202012Validator
from mcp import ClientSession, McpError, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

from build_candidates import DEFAULTS, FULL, HERE, ROOT, build, write_json
from ep_mcp.adapters.ep import FixtureEPProvider, OfflineEPProvider
from ep_mcp.models.measurement_report import EPMeasurementValidationReport
from ep_mcp.models.observation import Observation
from ep_mcp.services.assessment import CandidateDossier
from ep_mcp.services.metadata import MetadataResolver

TOOLS = {
    "list_ep_candidates",
    "get_ep_candidate",
    "validate_ep_measurements",
    "search_catalog_counterparts",
    "search_xray_counterparts",
    "get_historical_xray_constraints",
    "search_gcn_context",
    "assess_stellar_flare",
    "assess_agn",
    "vet_ep_candidate",
}
# Three baseline directions followed by six additional sources from the full table.
LIVE_TARGETS = {
    "3181368",  # Crab
    "3181402",  # Mrk 1044
    "3181275",  # alf Aur
    "3177919",  # gam Cas
    "3179140",  # WXT J215152+083352 (unverified)
    "3178996",  # ACO 85
    "3179228",  # SNR B0102-72.3
    "3174850",  # EV Lac
    "3174936",  # NGC 7469
}
MISSING_COUNTERPART = "test-identifier-with-no-archive-match"
ASSESSMENTS = {
    "assess_stellar_flare": "stellar_flare",
    "assess_agn": "agn_activity",
}
REQUIRED_ARCHIVE_OPERATIONS = {
    ("SIMBAD", "cone_search", None),
    ("NED", "cone_search", None),
    ("Gaia", "cone_search", "DR3"),
    ("ROSAT", "cone_search", "2RXS"),
    ("eROSITA", "cone_search", "DR1_Main"),
    ("ROSAT", "query_coverage", "ROSMASTER"),
    ("HiLIGT", "query_history", None),
    ("HiLIGT", "query_history", "eRASS1"),
    ("eROSITA", "query_history", "DR1_eRASS1"),
    ("GCN Circulars", "search_events", None),
}
Json = dict[str, Any]


def archive_operation(outcome: Json) -> tuple[str, str, str | None]:
    return outcome["provider"], outcome["operation"], outcome["release"]


class Replay:
    """Keep the results and validations tied to the actual MCP requests."""

    def __init__(
        self,
        mode: str,
        client: ClientSession,
        trace: TextIO,
        output: Path,
        gcn_pages: int,
        literal_gcn: bool,
    ):
        self.mode = mode
        self.client = client
        self.trace = trace
        self.output = output
        self.gcn_pages = gcn_pages
        self.literal_gcn = literal_gcn
        self.tools: dict[str, Any] = {}
        self.tool_statuses: dict[str, Counter[str]] = defaultdict(Counter)
        self.provider_statuses: dict[str, Counter[str]] = defaultdict(Counter)
        self.cases: list[Json] = []
        self.live_vetting: dict[str, Json] = {}
        self.gcn_pagination: dict[str, list[Json]] = {}
        self.failures: list[str] = []
        self.assertions = 0
        self.resources = 0

    def check(self, condition: object, message: str) -> None:
        self.assertions += 1
        if not condition:
            self.failures.append(message)

    def log(self, method: str, arguments: Json, **data: Any) -> None:
        print(
            json.dumps(
                {"method": method, "arguments": arguments, **data}, ensure_ascii=False
            ),
            file=self.trace,
            flush=True,
        )

    async def setup(self) -> None:
        for name, request in (
            ("initialize", self.client.initialize),
            ("tools/list", self.client.list_tools),
            ("resources/list", self.client.list_resources),
            ("resources/templates/list", self.client.list_resource_templates),
        ):
            reply = await request()
            data = reply.model_dump(mode="json", by_alias=True, exclude_unset=True)
            self.log(name, {}, response=data)
            if name == "tools/list":
                self.tools = {tool["name"]: tool for tool in data["tools"]}
            elif name == "resources/list":
                self.check(
                    any(
                        item["uri"] == "ep://capabilities" for item in data["resources"]
                    ),
                    name,
                )
            elif name == "resources/templates/list":
                self.check(
                    any(
                        item["uriTemplate"] == "ep://results/{snapshot_id}"
                        for item in data["resourceTemplates"]
                    ),
                    name,
                )
            else:
                self.check(data["serverInfo"]["name"] == "ep-mcp", name)
        self.check(self.tools.keys() == TOOLS, "Complete MCP tool inventory")
        for tool in self.tools.values():
            self.check(tool["annotations"]["readOnlyHint"], tool["name"] + " read-only")
            for key in ("inputSchema", "outputSchema"):
                Draft202012Validator.check_schema(tool[key])
        _, capabilities = await self.resource("ep://capabilities", "capabilities")
        self.check(capabilities["candidate_mode"] == self.ep_mode, "Candidate mode")
        self.check(
            capabilities["live_candidate_metadata"] == "disabled", "Live EP disabled"
        )
        self.check(capabilities["local_candidate_snapshot"], "Local candidate snapshot")

    @property
    def ep_mode(self) -> str:
        return "fixture" if self.mode == "fixture" else "offline"

    async def resource(self, uri: str, case: str) -> tuple[str, Json]:
        reply = await self.client.read_resource(AnyUrl(uri))
        raw = reply.model_dump(mode="json", by_alias=True, exclude_unset=True)
        self.log("resources/read", {"uri": uri}, response=raw, case=case)
        (content,) = raw["contents"]
        self.check(
            content["mimeType"] == "application/json", case + " resource MIME type"
        )
        payload = content["text"]
        (self.output / "resources" / f"{case}.json").write_bytes(
            payload.encode("utf-8")
        )
        self.resources += 1
        return payload, json.loads(payload)

    async def call(
        self,
        case: str,
        name: str,
        arguments: Json,
        expected: str | None = None,
        *,
        invalid_schema: bool = False,
    ) -> tuple[Json, Json | None, Json]:
        schema = self.tools[name]
        self.check(
            Draft202012Validator(schema["inputSchema"]).is_valid(arguments)
            != invalid_schema,
            f"{case} input schema",
        )
        started = perf_counter()
        try:
            reply = await self.client.call_tool(name, arguments)
        except McpError as exc:
            self.log(
                "tools/call",
                {"name": name, "arguments": arguments},
                error=exc.error.model_dump(mode="json"),
                case=case,
            )
            self.tool_statuses[name]["protocol_error"] += 1
            self.failures.append(f"{case} MCP error: {exc}")
            return {}, None, {}

        raw = reply.model_dump(mode="json", by_alias=True, exclude_unset=True)
        self.log(
            "tools/call",
            {"name": name, "arguments": arguments},
            response=raw,
            case=case,
        )
        body = reply.structuredContent
        elapsed = round(perf_counter() - started, 3)
        if body is None:
            self.check(False, f"{case} has no structured reply")
            self.tool_statuses[name]["no_structured_reply"] += 1
            return {}, None, {}
        schema_error = next(
            Draft202012Validator(schema["outputSchema"]).iter_errors(body), None
        )
        self.check(schema_error is None, f"{case} output schema: {schema_error}")
        self.check(
            json.loads(raw["content"][0]["text"]) == body,
            f"{case} text/structured parity",
        )
        status = body["status"]
        self.check(
            reply.isError == (status in {"invalid_input", "error"}),
            f"{case} MCP error flag",
        )
        self.check(
            body["synthetic"] == (self.mode == "fixture"),
            f"{case} synthetic designation",
        )
        self.check(
            body["ep_mode"] == self.ep_mode and body["archive_mode"] == self.mode,
            f"{case} execution modes",
        )
        self.check(
            status != "error" and (expected is None or status == expected),
            f"{case} expected {expected or 'no internal error'}, got {status}",
        )
        self.tool_statuses[name][status] += 1
        providers = []
        for provider in body["provider_outcomes"]:
            outcome = provider["outcome"]
            key = f"{outcome['provider']} | {outcome['operation']} | {outcome['release'] or '-'}"
            self.provider_statuses[key][outcome["status"]] += 1
            providers.append(
                {
                    "provider_operation_release": key,
                    "status": outcome["status"],
                    "detail": outcome["detail"],
                    "returned_count": provider["returned_count"],
                    "total_count": provider["total_count"],
                    "query_complete": provider["query_complete"],
                    "truncated": provider["truncated"],
                    "next_cursor": provider["next_cursor"],
                    "warnings": provider["warnings"],
                }
            )
        details = None
        result = body.get("result")
        if ref := body.get("details"):
            raw_text, details = await self.resource(ref["uri"], case)
            result = result if result is not None else details
            if name == "validate_ep_measurements":
                model = EPMeasurementValidationReport.model_validate_json(raw_text)
                digest = result["report_sha256"]
            elif name == "vet_ep_candidate":
                model = CandidateDossier.model_validate_json(raw_text)
                digest = result["dossier_sha256"]
            else:
                model = digest = None
            if model is not None:
                self.check(
                    model.canonical_json() == raw_text, f"{case} canonical resource"
                )
                self.check(
                    hashlib.sha256(raw_text.encode("utf-8")).hexdigest() == digest,
                    f"{case} resource hash",
                )
        self.cases.append(
            {
                "case": case,
                "tool": name,
                "status": status,
                "is_error": reply.isError,
                "elapsed_seconds": elapsed,
                "resource": f"resources/{case}.json" if details is not None else None,
                "warnings": body["warnings"],
                "providers": providers,
            }
        )
        return result or {}, details, body

    async def pages(self, rows: list[Observation]) -> None:
        items = []
        arguments: Json = {"limit": 20}
        while True:
            result, _, _ = await self.call(
                f"page-{len(items):03d}",
                "list_ep_candidates",
                arguments,
                "ok",
            )
            if not result:
                break
            items.extend(result["items"])
            cursor = result["next_cursor"]
            if cursor is None:
                break
            if not self.valid_cursor(cursor, len(items), arguments.get("cursor", "0")):
                break
            arguments = {"limit": 20, "cursor": cursor}
        self.check(
            [(item["identity"]["id"], item["evidence_id"]) for item in items]
            == [(row.identity.id, row.provenance.evidence_id) for row in rows],
            "Pagination preserves candidate order and row evidence",
        )
        observed = min(row.timing.obs_time for row in rows if row.timing.obs_time)
        stamp = observed.isoformat()
        filtered, _, _ = await self.call(
            "inclusive-utc-window",
            "list_ep_candidates",
            {
                "limit": 20,
                "window": {"start": stamp, "end": stamp},
            },
            "ok",
        )
        self.check(
            [item["identity"]["id"] for item in filtered.get("items", [])]
            == [row.identity.id for row in rows if row.timing.obs_time == observed],
            "Inclusive UTC observation filter",
        )
        await self.call(
            "past-last-page", "list_ep_candidates", {"cursor": str(len(rows))}, "empty"
        )
        await self.call(
            "unknown-id",
            "get_ep_candidate",
            {"candidate_id": "wxt-test-absent"},
            "empty",
        )
        await self.call(
            "invalid-page-size",
            "list_ep_candidates",
            {"limit": 0},
            "invalid_input",
            invalid_schema=True,
        )

    def valid_cursor(self, cursor: str, count: int, previous: str) -> bool:
        valid = cursor == str(count) and int(cursor) > int(previous)
        self.check(valid, f"Pagination cursor advances from {previous} to {cursor}")
        return valid

    async def follow_gcn(self, key: str, event: Json, result: Json) -> None:
        """Resume up to the requested number of pages using the original search."""
        seen: set[str] = set()
        pages: list[Json] = []
        self.gcn_pagination[key] = pages
        for page_number in range(1, self.gcn_pages + 1):
            if not result:
                self.check(False, f"{key} GCN page {page_number} returned no response")
                break
            (page,) = result["queries"]
            outcome = page["outcome"]
            ids = [str(item["original"]["circularId"]) for item in page["items"]]
            cursor = page["next_cursor"]
            self.check(
                outcome["query"].get("page") == page_number, f"{key} GCN page number"
            )
            self.check(
                len(ids) == len(set(ids)) and not seen.intersection(ids),
                f"{key} GCN page {page_number} contains only new Circular IDs",
            )
            self.check(
                outcome["status"] in {"ok", "empty", "partial"},
                f"{key} GCN page {page_number} upstream status",
            )
            pages.append(
                {
                    "page": page_number,
                    "record_ids": ids,
                    "total_count": page["total_count"],
                    "status": outcome["status"],
                    "query_complete": page["query_complete"],
                    "next_cursor": cursor,
                }
            )
            seen.update(ids)
            if not cursor or page_number == self.gcn_pages:
                break
            result, _, _ = await self.call(
                f"{key}-gcn-page-{page_number + 1}",
                "search_gcn_context",
                {**event, "cursor": cursor},
            )

    async def candidate(self, row: Observation) -> None:
        key = row.identity.id
        assert key is not None
        target = {"candidate_id": key}
        retrieved, _, _ = await self.call(
            f"{key}-get", "get_ep_candidate", target, "ok"
        )
        self.check(
            retrieved == row.model_dump(mode="json"), f"{key} full candidate round trip"
        )
        summary, validation, _ = await self.call(
            f"{key}-validation",
            "validate_ep_measurements",
            target,
            "partial",
        )
        self.check(
            summary.get("candidate_id") == key
            and validation is not None
            and validation["candidate_source"] == self.ep_mode,
            f"{key} measurement validation",
        )
        if validation is not None:
            findings = validation["findings"]
            for field, status in {
                "candidate_record": "validated",
                "live_candidate_metadata": "skipped",
                "numerical_light_curve": "skipped",
                "numerical_spectrum": "skipped",
                "metadata_fields.metadata.adopted_radius_arcsec": "policy_default",
                "metadata_fields.metadata.pos_err_containment_probability": "confirmed",
                "metadata_fields.metadata.flux_energy_band_kev": "inferred",
                "metadata_fields.metadata.flux_statistic": "unresolved",
                "metadata_fields.metadata.flux_absorption": "unresolved",
                "metadata_fields.metadata.physical_duration": "unresolved",
            }.items():
                self.check(findings[field]["status"] == status, f"{key} {field}")
            self.check(
                not validation["anonymous_availability_requested"],
                f"{key} EP product probes disabled",
            )

        expected = {"offline": "unavailable", "fixture": "ok"}.get(self.mode)
        ra, dec = row.localization.ra, row.localization.dec
        radius = row.localization.radius_arcsec
        assert ra is not None and dec is not None and radius is not None
        cone = {
            "position": {"ra_deg": ra, "dec_deg": dec, "frame": "FK5_J2000"},
            "radius_arcsec": radius.value,
        }
        event: Json = {
            "name": key
            if self.mode == "fixture"
            else row.identity.ep_name
            or row.identity.wxt_name
            or row.classification.simbad_name
            or row.identity.src_name
            or key
        }
        if self.literal_gcn:
            event["literal_name"] = True
        await self.call(
            f"{key}-catalogue",
            "search_catalog_counterparts",
            target,
            expected,
        )
        xray, _, _ = await self.call(
            f"{key}-xray", "search_xray_counterparts", cone, expected
        )
        history, _, _ = await self.call(
            f"{key}-history",
            "get_historical_xray_constraints",
            cone,
            expected,
        )
        gcn, _, _ = await self.call(f"{key}-gcn", "search_gcn_context", event, expected)
        if self.gcn_pages > 1:
            await self.follow_gcn(key, event, gcn)
        if self.mode == "fixture":
            self.check(
                xray["queries"][0]["items"][0]["quantity"] == "count_rate",
                "Fixture ROSAT detection retains count/s",
            )
            self.check(
                history["measurements"][0]["outcome"]["status"] == "nondetection",
                "Fixture HiLIGT upper limit",
            )
            self.check(
                history["coverage"][0]["outcome"]["coverage"] == "unknown",
                "Fixture pointing does not establish sensitivity",
            )
            self.check(gcn["queries"][0]["items"], "Fixture GCN circular returned")
        _, dossier, vet_reply = await self.call(
            f"{key}-vet", "vet_ep_candidate", {**target, "gcn": event}, expected
        )
        if self.mode == "live":
            outcomes = vet_reply.get("provider_outcomes", [])
            self.live_vetting[key] = {
                "status": vet_reply.get("status"),
                "triage": dossier["triage"] if dossier else None,
                "complete": bool(
                    dossier
                    and dossier["triage"] != "incomplete_search"
                    and vet_reply["status"] in {"ok", "empty"}
                    and REQUIRED_ARCHIVE_OPERATIONS
                    <= {archive_operation(entry["outcome"]) for entry in outcomes}
                    and all(entry["query_complete"] for entry in outcomes)
                ),
            }
        self.check(
            dossier is not None
            and dossier["association"]["observation"]["identity"]["id"] == key,
            f"{key} vetting dossier identity",
        )
        if dossier and vet_reply["details"]:
            snapshot = vet_reply["details"]["snapshot_id"]
            for name, hypothesis in ASSESSMENTS.items():
                matches = [
                    item
                    for item in dossier["hypotheses"]
                    if item["name"] == hypothesis and item["identifiers"]
                ]
                if self.mode == "fixture":
                    self.check(
                        matches, f"Fixture has a selectable {hypothesis} hypothesis"
                    )
                counterpart = (
                    matches[0]["identifiers"][0] if matches else MISSING_COUNTERPART
                )
                expected_assessment = expected if self.mode != "live" else None
                assessment, _, body = await self.call(
                    f"{key}-{name}",
                    name,
                    {
                        **target,
                        "counterpart_id": counterpart,
                        "snapshot_id": snapshot,
                    },
                    expected_assessment,
                )
                if matches:
                    self.check(
                        assessment.get("hypothesis") == matches[0],
                        f"{key} {name} matches vetting hypothesis",
                    )
                else:
                    self.check(
                        not assessment and bool(body.get("warnings")),
                        f"{key} {name} reports missing counterpart",
                    )
        print(f"{self.mode} {key}: completed", flush=True)

    def save(self, target_ids: list[str], fatal_error: str | None) -> None:
        self.check(
            self.tool_statuses.keys() == TOOLS, "All tool names called in this mode"
        )
        write_json(
            self.output / "summary.json",
            {
                "mode": self.mode,
                "target_ids": target_ids,
                "tool_calls": sum(
                    sum(counts.values()) for counts in self.tool_statuses.values()
                ),
                "tool_statuses": self.tool_statuses,
                "provider_statuses": self.provider_statuses,
                "resource_reads": self.resources,
                "assertions": self.assertions,
                "failures": self.failures,
                "fatal_error": fatal_error,
                "live_vetting": self.live_vetting,
                "gcn_pagination": self.gcn_pagination,
                "literal_gcn": self.literal_gcn,
                "cases": self.cases,
            },
        )


async def run(
    mode: str,
    export: Path,
    output: Path,
    *,
    gcn_pages: int = 1,
    literal_gcn: bool = False,
    archive_timeout: int = 60,
    gaia_rows: int = 1000,
    ned_rows: int = 1000,
    dossier_gcn_pages: int = 8,
) -> int:
    output.mkdir(parents=True, exist_ok=True)
    (output / "resources").mkdir(exist_ok=True)
    resolver = MetadataResolver(DEFAULTS)
    fixture = mode == "fixture"
    ep_mode = "fixture" if fixture else "offline"
    provider = (
        FixtureEPProvider(resolver) if fixture else OfflineEPProvider(export, resolver)
    )
    rows = list(provider.list_candidates())
    candidate_ids = [row.identity.id for row in rows if row.identity.id is not None]
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "ep_mcp",
            "--ep-mode",
            ep_mode,
            "--archive-mode",
            mode,
            "--scientific-defaults",
            str(DEFAULTS),
            "--archive-timeout",
            str(archive_timeout),
            "--archive-gaia-rows",
            str(gaia_rows),
            "--archive-ned-rows",
            str(ned_rows),
            "--archive-gcn-pages",
            str(dossier_gcn_pages),
            "--archive-concurrency",
            "4",
        ]
        + ([] if fixture else ["--offline-record-path", str(export)]),
        env={
            key: os.environ[key]
            for key in (
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "ALL_PROXY",
                "NO_PROXY",
                "http_proxy",
                "https_proxy",
                "all_proxy",
                "no_proxy",
                "SSL_CERT_FILE",
                "SSL_CERT_DIR",
                "REQUESTS_CA_BUNDLE",
            )
            if key in os.environ
        }
        if mode == "live"
        else {},
        cwd=str(ROOT),
    )
    target_ids = candidate_ids
    with (
        (output / "server-stderr.jsonl").open("w", encoding="utf-8") as stderr,
        (output / "mcp-transcript.jsonl").open("w", encoding="utf-8") as trace,
    ):
        async with (
            stdio_client(params, errlog=stderr) as (reader, writer),
            ClientSession(
                reader,
                writer,
                read_timeout_seconds=timedelta(
                    seconds=max(100, archive_timeout + 20, 10 * dossier_gcn_pages + 30)
                ),
            ) as client,
        ):
            replay = Replay(mode, client, trace, output, gcn_pages, literal_gcn)
            fatal_error = None
            try:
                await replay.setup()
                await replay.pages(rows)
                for row in rows:
                    try:
                        await replay.candidate(row)
                    except Exception as exc:
                        if mode != "live":
                            raise
                        replay.failures.append(
                            f"{row.identity.id}: {type(exc).__name__}: {exc}"
                        )
                        print(f"live {row.identity.id}: failed", flush=True)
            except Exception as exc:
                fatal_error = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                replay.save(target_ids, fatal_error)
    incomplete_live = mode == "live" and any(
        not replay.live_vetting.get(key, {}).get("complete") for key in target_ids
    )
    return int(bool(replay.failures) or incomplete_live)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive-mode", choices=("offline", "fixture", "live"), required=True
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--literal-gcn", action="store_true")
    parser.add_argument("--archive-timeout", type=int, default=60)
    parser.add_argument("--gaia-rows", type=int, default=1000)
    parser.add_argument("--ned-rows", type=int, default=1000)
    parser.add_argument("--dossier-gcn-pages", type=int, default=8)
    parser.add_argument(
        "--candidate-id",
        action="append",
        help="Limit a live run to the named WXT candidate ID. Can be repeated.",
    )
    parser.add_argument(
        "--gcn-pages",
        type=int,
        choices=range(1, 4),
        default=1,
        help="Maximum Circular pages per live candidate, including the first page.",
    )
    args = parser.parse_args()
    if args.gcn_pages > 1 and args.archive_mode != "live":
        parser.error("--gcn-pages requires --archive-mode live")
    if args.candidate_id and (args.archive_mode != "live" or not args.output):
        parser.error("--candidate-id requires --archive-mode live and --output")
    output = args.output or HERE / "runs" / (
        "live-nine" if args.archive_mode == "live" else args.archive_mode
    )
    export = (
        build(FULL, output, candidate_ids=set(args.candidate_id or LIVE_TARGETS))
        if args.archive_mode == "live"
        else HERE / "candidates.json"
    )
    raise SystemExit(
        asyncio.run(
            run(
                args.archive_mode,
                export,
                output,
                gcn_pages=args.gcn_pages,
                literal_gcn=args.literal_gcn,
                archive_timeout=args.archive_timeout,
                gaia_rows=args.gaia_rows,
                ned_rows=args.ned_rows,
                dossier_gcn_pages=args.dossier_gcn_pages,
            )
        )
    )
