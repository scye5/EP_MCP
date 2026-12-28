"""Exercise all server tools and resource links over a real stdio connection."""

import asyncio
import hashlib
import json
import os
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import timedelta
from importlib.resources import files
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from mcp import ClientSession, McpError, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.adapters.ep import FixtureEPProvider
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.config import ServerConfig
from ep_mcp.models.measurement_report import EPMeasurementValidationReport
from ep_mcp.server import open_server
from ep_mcp.services.assessment import CandidateDossier

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "docs/examples/sim-001-dossier.json"
EXPORT = ROOT / "src/ep_mcp/adapters/data/synthetic_export.json"
POSITION = {"ra_deg": 2, "dec_deg": -4, "frame": "FK5_J2000"}
XRAY = {"position": POSITION, "radius_arcsec": 90}
CANDIDATE = {"candidate_id": "SIM-001"}
EXPECTED = {
    "check_ep_coverage",
    "get_ep_products",
    "search_ep_fxt",
    "list_recent_wxt_detections",
    "get_ep_ta_reviews",
    "list_pipeline_no_match_history",
    "search_wxt_observations",
    "get_ep_measurement_history",
    "get_ep_first_observation",
    "search_wxt_history",
    "resolve_ep_target",
    "get_ep_observation",
    "list_ep_transient_candidates",
    "search_ep_alerts",
    "get_ep_alerts",
    "list_ep_candidates",
    "get_ep_candidate",
    "validate_ep_measurements",
    "search_catalog_counterparts",
    "search_xray_counterparts",
    "search_archive_evidence",
    "get_historical_xray_constraints",
    "search_gcn_context",
    "assess_stellar_flare",
    "assess_agn",
    "vet_ep_candidate",
    "screen_ep_candidates",
}


def test_stdio_workflow(tmp_path):
    async def run():
        executable = Path(sysconfig.get_path("scripts")) / (
            "ep-mcp.exe" if os.name == "nt" else "ep-mcp"
        )
        assert executable.is_file()
        params = StdioServerParameters(
            command=str(executable),
            args=["--ep-mode", "fixture", "--archive-mode", "fixture"],
            cwd=tmp_path,
        )
        with (tmp_path / "stderr.jsonl").open("w+") as stderr:
            async with (
                stdio_client(params, errlog=stderr) as (reader, writer),
                ClientSession(
                    reader, writer, read_timeout_seconds=timedelta(seconds=10)
                ) as client,
            ):
                async with asyncio.timeout(15):
                    initialized = await client.initialize()
                assert initialized.serverInfo.name == "ep-mcp"
                assert initialized.capabilities.resources is not None
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                assert tools.keys() == EXPECTED
                for name, query in (
                    ("search_ep_alerts", {
                        "window": {
                            "start": "2025-08-02T10:20:00Z",
                            "end": "2025-08-02T11:10:00Z",
                        },
                    }),
                    ("get_ep_alerts", {"obs_id": "06800000790"}),
                ):
                    reply = await client.call_tool(name, query)
                    body = reply.structuredContent
                    Draft202012Validator(tools[name].outputSchema).validate(body)
                    assert body["status"] == "unavailable" and not body["synthetic"]
                    if name == "get_ep_alerts":
                        sources = body["result"]["sources"]
                        assert [(source["source"], source["status"]) for source in sources] == [
                            ("gcn", "unavailable"), ("atel", "unavailable")
                        ]
                        assert all(source["items"] is None for source in sources)
                    else:
                        assert body["result"] == {"status": "unsupported", "items": None}
                for name in ("search_catalog_counterparts", "vet_ep_candidate"):
                    schema = Draft202012Validator(tools[name].inputSchema)
                    search = {"frame": POSITION["frame"], "rationale": "Fixture check"}
                    assert not schema.is_valid({"position": POSITION})
                    assert not schema.is_valid({"position": POSITION, "search": search})
                    search["radius_override_arcsec"] = 210
                    schema.validate({"position": POSITION, "search": search})
                    schema.validate(CANDIDATE)
                for tool in tools.values():
                    assert tool.annotations.readOnlyHint is True
                    assert tool.inputSchema["additionalProperties"] is False
                    Draft202012Validator.check_schema(tool.inputSchema)
                    Draft202012Validator.check_schema(tool.outputSchema)
                assert tools["get_ep_candidate"].inputSchema["required"] == [
                    "candidate_id"
                ]
                assert (
                    tools["search_xray_counterparts"].inputSchema["properties"][
                        "radius_arcsec"
                    ]["maximum"]
                    == 3600
                )

                async def call(name, arguments, status="ok"):
                    reply = await client.call_tool(name, arguments)
                    assert not reply.isError, reply.content
                    body = reply.structuredContent
                    Draft202012Validator(tools[name].outputSchema).validate(body)
                    assert body["status"] == status
                    assert body["synthetic"]
                    assert json.loads(reply.content[0].text) == body
                    return body

                page = (await call("list_ep_candidates", {"limit": 1}))["result"]
                assert page["items"][0]["identity"]["id"] == "SIM-001"
                second = await call(
                    "list_ep_candidates", {"cursor": page["next_cursor"], "limit": 1}
                )
                assert second["result"]["items"][0]["identity"]["id"] == "SIM-002"
                assert (
                    await call("get_ep_candidate", {"candidate_id": "absent"}, "empty")
                )["result"] is None

                candidate = (await call("get_ep_candidate", CANDIDATE))["result"]
                assert candidate["provenance"]["context"]["synthetic"]
                assert (
                    candidate["metadata"]["pos_err_containment_probability"]["status"]
                    == "confirmed"
                )
                first_validation = await call(
                    "validate_ep_measurements", CANDIDATE, "partial"
                )
                second_validation = await call(
                    "validate_ep_measurements", CANDIDATE, "partial"
                )
                assert first_validation["result"] == second_validation["result"]
                assert first_validation["result"]["outcome"] == "partial"
                (validation_contents,) = (
                    await client.read_resource(
                        AnyUrl(first_validation["details"]["uri"])
                    )
                ).contents
                validation = EPMeasurementValidationReport.model_validate_json(
                    validation_contents.text
                )
                assert validation.canonical_json() == validation_contents.text
                assert (
                    validation.sha256() == first_validation["result"]["report_sha256"]
                )
                assert validation.candidate_source == "fixture"
                assert validation.capabilities.live_candidate_metadata == "disabled"
                assert (
                    validation.findings["live_candidate_metadata"].status == "skipped"
                )
                assert validation.findings["numerical_spectrum"].status == "skipped"
                assert (
                    validation.findings[
                        "metadata_fields.metadata.flux_energy_band_kev"
                    ].status
                    == "inferred"
                )

                association = (await call("search_catalog_counterparts", CANDIDATE))[
                    "result"
                ]
                assert [row["outcome"]["status"] for row in association["queries"]] == [
                    "ok",
                    "empty",
                    "empty",
                ]
                assert association["status"] == "single_candidate"
                (counterpart_id,) = association["alternatives"][0]["identifiers"]

                await call("search_archive_evidence", {**XRAY, "dataset": "allwise"}, "unavailable")
                xray = (await call("search_xray_counterparts", XRAY))["result"]
                assert xray["queries"][0]["items"][0]["quantity"] == "count_rate"
                history = (await call("get_historical_xray_constraints", XRAY))[
                    "result"
                ]
                assert history["measurements"][0]["outcome"]["status"] == "nondetection"
                assert history["coverage"][0]["outcome"]["coverage"] == "unknown"
                assert (await call("search_gcn_context", {"name": "SIM-001"}))[
                    "result"
                ]["queries"][0]["items"]
                assert (await call("search_gcn_context", {"name": "missing"}, "empty"))[
                    "result"
                ]["queries"][0]["items"] == []

                vet = await call("vet_ep_candidate", CANDIDATE)
                assert vet["result"]["triage"] == "single_returned_candidate"
                assert vet["result"]["description"] is None
                assert len(vet["provider_outcomes"]) == 10
                uri = AnyUrl(vet["details"]["uri"])
                (snapshot,) = (await client.read_resource(uri)).contents
                assert snapshot.mimeType == "application/json"
                dossier = CandidateDossier.model_validate_json(snapshot.text)
                assert dossier.workflow_version == "ep-investigation-v1"
                paged = []
                next_uri = vet["details"]["first_page_uri"]
                while next_uri:
                    (part,) = (await client.read_resource(AnyUrl(next_uri))).contents
                    page = json.loads(part.text)
                    paged.append(page["text"])
                    next_uri = page["next_uri"]
                assert len(paged) == vet["details"]["page_count"]
                assert "".join(paged) == snapshot.text
                assert (
                    vet["result"]["dossier_sha256"]
                    == hashlib.sha256(snapshot.text.encode("utf-8")).hexdigest()
                )
                assert vet["result"]["execution"]["elapsed_seconds"] >= 0
                assert (
                    vet["result"]["execution"]["target_source"] == "provider_snapshot"
                )
                example = CandidateDossier.model_validate_json(EXAMPLE.read_text())
                assert snapshot.text == example.canonical_json()
                repeated = await call("vet_ep_candidate", CANDIDATE)
                (replay,) = (
                    await client.read_resource(AnyUrl(repeated["details"]["uri"]))
                ).contents
                assert snapshot.text == replay.text
                assert (
                    vet["result"]["dossier_sha256"]
                    == repeated["result"]["dossier_sha256"]
                )
                assert dossier.association.observation.identity.id == "SIM-001"
                assert (
                    dossier.gcn_queries[0].items[0].provenance[0].release
                    == "synthetic-v1"
                )
                assert len(dossier.hypotheses) == 3
                assert dossier.history is not None and dossier.history.groups
                templates = await client.list_resource_templates()
                assert (
                    templates.resourceTemplates[0].uriTemplate
                    == "ep://results/{snapshot_id}"
                )

                pair = {**CANDIDATE, "counterpart_id": counterpart_id}
                selected = await call(
                    "vet_ep_candidate",
                    {**CANDIDATE, "history_counterpart_id": counterpart_id},
                )
                (selected_resource,) = (
                    await client.read_resource(AnyUrl(selected["details"]["uri"]))
                ).contents
                selected_dossier = CandidateDossier.model_validate_json(
                    selected_resource.text
                )
                assert selected_dossier.counterpart_history.reused_candidate_center
                assert len(selected["provider_outcomes"]) == 10

                incomplete = await call(
                    "vet_ep_candidate", {"candidate_id": "SIM-002"}, "partial"
                )
                (incomplete_resource,) = (
                    await client.read_resource(AnyUrl(incomplete["details"]["uri"]))
                ).contents
                incomplete_dossier = CandidateDossier.model_validate_json(
                    incomplete_resource.text
                )
                assert (
                    incomplete_dossier.association.observation.identity.id == "SIM-002"
                )
                assert incomplete_dossier.association.region is None
                description = incomplete["result"]["description"]
                assert "Completed queries (0)" in description
                assert "not_queried" in description
                assert "Processed EP position is missing or quarantined." in description
                assert {
                    item["outcome"]["status"]
                    for item in incomplete["provider_outcomes"]
                } == {"not_queried"}

                star = await call(
                    "assess_stellar_flare",
                    {**pair, "snapshot_id": vet["details"]["snapshot_id"]},
                )
                assert star["result"]["hypothesis"]["name"] == "stellar_flare"
                short_pair = {**pair, "counterpart_id": "synthetic-star-a"}
                short_star = await call("assess_stellar_flare", short_pair)
                assert short_star["result"]["hypothesis"] == star["result"]["hypothesis"]
                agn = await call("assess_agn", pair)
                assert (
                    agn["result"]["hypothesis"]["transient_agn_assessment"]
                    == "insufficient_evidence"
                )
                assert (
                    agn["result"]["hypothesis"]["host_agn_status"] == "not_established"
                )
            stderr.seek(0)
            logs = [json.loads(line) for line in stderr]
            assert logs[0]["event"] == "server_started"
            assert logs[-1]["event"] == "server_stopping"

    asyncio.run(run())


def test_offline_server_is_bound_to_one_connection():
    async def run():
        config = ServerConfig(
            ep_mode="offline", archive_mode="offline", offline_record_path=EXPORT
        )
        async with open_server(config) as server:
            async with create_connected_server_and_client_session(server) as client:
                report = await client.call_tool("validate_ep_measurements", CANDIDATE)
                assert report.structuredContent["details"]
            with pytest.raises(RuntimeError, match="single stdio connection"):
                async with server.lifespan(server):
                    pytest.fail("second connection attached to an offline export")

    asyncio.run(run())


def test_process_lifecycle_and_stdout(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ep_mcp",
            "--ep-mode",
            "fixture",
            "--archive-mode",
            "fixture",
        ],
        input="",
        text=True,
        capture_output=True,
        cwd=tmp_path,
        timeout=10,
    )
    assert (result.returncode, result.stdout) == (0, "")
    assert [json.loads(line)["event"] for line in result.stderr.splitlines()] == [
        "server_started",
        "server_stopping",
    ]


@pytest.mark.parametrize(
    "args, reason",
    [
        (["--ep-mode", "live"], "Live EP access"),
        (
            [
                "--ep-mode",
                "offline",
                "--offline-record-path",
                "/private/nonexistent-token",
            ],
            "JSON export",
        ),
        (["--ep-mode", "fixture", "--archive-mode", "live"], "offline EP export"),
        (["--ep-mode", "private-token"], "Invalid command line"),
    ],
)
def test_process_rejects_unusable_configuration(args, reason, tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("EP_")}
    result = subprocess.run(
        [sys.executable, "-m", "ep_mcp", *args],
        input="",
        text=True,
        capture_output=True,
        cwd=tmp_path,
        env=env,
        timeout=10,
    )
    assert (result.returncode, result.stdout) == (2, "")
    log = json.loads(result.stderr)
    assert log["event"] == "startup_configuration_error" and reason in log["reason"]
    assert "private-token" not in result.stderr
    assert "nonexistent-token" not in result.stderr


def test_live_process_without_credential_keeps_stdio_available(tmp_path):
    env = {key: value for key, value in os.environ.items() if not key.startswith("EP_")}
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ep_mcp",
            "--ep-mode",
            "live",
            "--ep-start-time",
            "2026-01-01T00:00:00Z",
            "--ep-end-time",
            "2026-01-02T00:00:00Z",
        ],
        input="",
        text=True,
        capture_output=True,
        cwd=tmp_path,
        env=env,
        timeout=10,
    )
    assert (result.returncode, result.stdout) == (0, "")
    assert [json.loads(line)["event"] for line in result.stderr.splitlines()] == [
        "server_started",
        "server_stopping",
    ]


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("get_ep_candidate", {}),
        ("get_ep_candidate", {"candidate_id": "secret\nvalue"}),
        ("list_ep_candidates", {"limit": 51}),
        ("list_ep_candidates", {"limit": "1"}),
        ("list_ep_candidates", {"cursor": "-1"}),
        (
            "list_ep_candidates",
            {
                "window": {
                    "start": "2000-01-02T00:00:00Z",
                    "end": "2000-01-01T00:00:00Z",
                }
            },
        ),
        ("search_xray_counterparts", {**XRAY, "position": {**POSITION, "ra_deg": 360}}),
        (
            "search_xray_counterparts",
            {**XRAY, "position": {**POSITION, "dec_deg": -91}},
        ),
        ("search_xray_counterparts", {**XRAY, "radius_arcsec": 0}),
        ("search_xray_counterparts", {**XRAY, "radius_arcsec": 3601}),
        ("search_gcn_context", {}),
        ("vet_ep_candidate", {**CANDIDATE, "position": POSITION}),
        ("vet_ep_candidate", {"position": POSITION}),
        (
            "vet_ep_candidate",
            {
                **CANDIDATE,
                "search": {
                    "frame": "FK5_J2000",
                    "padding_arcsec": 3600,
                    "rationale": "test",
                },
            },
        ),
        (
            "assess_agn",
            {**CANDIDATE, "counterpart_id": "star", "snapshot_id": "0" * 32},
        ),
    ],
)
def test_invalid_inputs(name, arguments):
    async def run():
        async with (
            open_server(ServerConfig()) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await client.call_tool(name, arguments)
            assert (
                reply.isError and reply.structuredContent["status"] == "invalid_input"
            )
            assert "secret" not in reply.model_dump_json()

    asyncio.run(run())


def test_validation_messages_identify_fields_and_constraints():
    async def run():
        async with (
            open_server(ServerConfig()) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            for name, args, expected in (
                ("get_ep_candidate", {}, "candidate_id — Field required"),
                (
                    "list_ep_candidates",
                    {"limit": 51},
                    "limit — Input should be less than or equal to 50",
                ),
                (
                    "vet_ep_candidate",
                    {**CANDIDATE, "position": POSITION},
                    "supply one candidate_id, observation or position",
                ),
                (
                    "get_ep_candidate",
                    {**CANDIDATE, "secret-field": "private-value"},
                    "Unexpected field.",
                ),
            ):
                reply = await client.call_tool(name, args)
                assert reply.isError
                assert any(
                    expected in warning
                    for warning in reply.structuredContent["warnings"]
                )
                assert "secret-field" not in reply.model_dump_json()
                assert "private-value" not in reply.model_dump_json()

    asyncio.run(run())


def test_offline_archive_outages_and_synthetic_provenance():
    async def run():
        config = ServerConfig(
            ep_mode="offline", offline_record_path=EXPORT, archive_mode="offline"
        )
        async with (
            open_server(config) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            record = (
                await client.call_tool("get_ep_candidate", CANDIDATE)
            ).structuredContent
            assert record["status"] == "ok"
            assert record["synthetic"] and record["ep_mode"] == "offline"
            result = await client.call_tool("vet_ep_candidate", CANDIDATE)
            assert (
                not result.isError
                and result.structuredContent["status"] == "unavailable"
            )
            assert result.structuredContent["result"]["triage"] == "incomplete_search"
            assert {
                o["outcome"]["status"]
                for o in result.structuredContent["provider_outcomes"]
            } == {"unavailable"}

    asyncio.run(run())


@pytest.mark.parametrize("oversized_query", [False, True])
def test_provider_failure_partial_and_timeout_are_isolated(monkeypatch, oversized_query):
    async def configure(config, stack):
        archives = await open_archives(config, stack)
        simbad = archives.simbad.call

        async def partial(region):
            result = await simbad.run(region)
            result.outcome.status = "partial"
            result.warnings = ("Synthetic row omitted.",)
            result.truncated = True
            if oversized_query:
                result.outcome.query["adql"] = "x" * 30_000
            return result

        async def failure(region):
            raise RuntimeError("a private token")

        async def slow(region):
            await asyncio.sleep(2)

        return replace(
            archives,
            simbad=replace(archives.simbad, call=replace(simbad, invoke=partial)),
            ned=replace(archives.ned, call=replace(archives.ned.call, invoke=failure)),
            gaia=replace(archives.gaia, call=replace(archives.gaia.call, invoke=slow)),
        )

    monkeypatch.setattr("ep_mcp.server.open_archives", configure)

    async def run():
        async with (
            open_server(ServerConfig(archive_timeout=0.05)) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            reply = await client.call_tool("vet_ep_candidate", CANDIDATE)
            result = reply.structuredContent
            assert not reply.isError and result["status"] == "partial"
            assert result["result"]["triage"] == "incomplete_search"
            simbad, ned, gaia = result["provider_outcomes"][:3]
            assert simbad["outcome"]["status"] == "partial" and simbad["truncated"]
            assert gaia["outcome"]["retryable"] is True
            description = result["result"]["description"]
            assert "Completed queries (7)" in description
            assert "Incomplete queries (3)" in description
            assert "eROSITA synthetic-v1 / query_history: nondetection" in description
            assert "SIMBAD synthetic-v1 / cone_search: partial" in description
            assert "Results were truncated. Synthetic row omitted." in description
            assert "NED synthetic-v1 / cone_search: unavailable" in description
            assert "Archive adapter execution failed." in description
            assert "Gaia" in description and "deadline" in description
            if oversized_query:
                assert len(reply.content[0].text.encode("utf-8")) <= 24 * 1024
                assert simbad["outcome"]["query"] == {}
                assert "Provider diagnostics were shortened in this reply." in result[
                    "warnings"
                ]
            else:
                assert simbad["warnings"] == ["Synthetic row omitted."]
                assert ned["outcome"]["detail"] == "Archive adapter execution failed."
                assert "deadline" in gaia["outcome"]["detail"]
            assert "private token" not in reply.model_dump_json()
            assert result["result"]["counterpart_count"] == 1
            assert result["result"]["history_group_count"] > 0

    asyncio.run(run())


def test_separate_execution_error_and_bounded_output(monkeypatch):
    get = FixtureEPProvider.get_candidate

    def patched_get(self, detection_id):
        if detection_id == "private":
            raise OSError("secret internal path")
        result = get(self, detection_id)
        result.provenance.payload["large_fixture"] = "a" * 50_000
        return result

    monkeypatch.setattr(FixtureEPProvider, "get_candidate", patched_get)

    async def run():
        async with (
            open_server(ServerConfig()) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            error = await client.call_tool(
                "get_ep_candidate", {"candidate_id": "private"}
            )
            assert error.isError and error.structuredContent["status"] == "error"
            assert "secret internal path" not in error.model_dump_json()

            reply = await client.call_tool("get_ep_candidate", CANDIDATE)
            assert not reply.isError and reply.structuredContent["status"] == "ok"
            assert len(reply.model_dump_json()) < 2000
            body = reply.structuredContent
            assert body["result"] is None and body["details"]
            (resource,) = (
                await client.read_resource(AnyUrl(body["details"]["uri"]))
            ).contents
            assert (
                len(json.loads(resource.text)["provenance"]["payload"]["large_fixture"])
                == 50_000
            )
            with pytest.raises(McpError, match="Result reference is unavailable"):
                await client.read_resource(AnyUrl("ep://results/" + "0" * 32))

    asyncio.run(run())


def test_position_only_and_unsupported_history_filter():
    async def run():
        async with (
            open_server(ServerConfig()) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            result = await client.call_tool(
                "vet_ep_candidate",
                {
                    "position": POSITION,
                    "search": {
                        "frame": "FK5_J2000",
                        "radius_override_arcsec": 90,
                        "rationale": "synthetic test region",
                    },
                },
            )
            body = result.structuredContent
            assert body["status"] == "partial"
            (snapshot,) = (
                await client.read_resource(AnyUrl(body["details"]["uri"]))
            ).contents
            dossier = CandidateDossier.model_validate_json(snapshot.text)
            assert dossier.association.observation.photometry.flux is None
            assert dossier.gcn_queries[0].outcome.status == "not_queried"

            history = await client.call_tool(
                "get_historical_xray_constraints",
                {
                    **XRAY,
                    "window": {
                        "start": "1999-01-01T00:00:00Z",
                        "end": "2000-01-01T00:00:00Z",
                    },
                },
            )
            body = history.structuredContent
            assert body["status"] == "unavailable"
            assert {o["outcome"]["status"] for o in body["provider_outcomes"]} == {
                "unsupported"
            }
            assert body["result"]["groups"] == []

    asyncio.run(run())


def test_live_archive_contexts_close_without_queries():
    async def run():
        config = ServerConfig(
            ep_mode="offline", archive_mode="live", offline_record_path=EXPORT,
            nadc_first=False,
        )
        async with AsyncExitStack() as stack:
            archives = await open_archives(config, stack)
            provider = archives.simbad.call.invoke.__self__
            fallback = provider.fallback
            assert fallback is not None and not fallback.http.client.is_closed
            assert not provider.http.client.is_closed
        assert provider.http.client.is_closed
        assert fallback.http.client.is_closed

    asyncio.run(run())


def test_packaged_defaults_match_project_policy():
    bundled = (
        files("ep_mcp.services").joinpath("data/scientific_defaults.yaml").read_bytes()
    )
    assert bundled == (ROOT / "config/scientific_defaults.yaml").read_bytes()

