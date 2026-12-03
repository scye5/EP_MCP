"""Opt-in STDIO investigation using an authorized live TDIC candidate."""

import asyncio
import hashlib
import os
import sys
from datetime import timedelta

import pytest
from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

from ep_mcp.services.assessment import CandidateDossier


@pytest.mark.skipif(
    os.getenv("EP_TDIC_E2E_LIVE") != "1",
    reason="requires opt-in TDIC and public-archive end-to-end access",
)
def test_authorized_candidate_investigation_stdio(tmp_path):
    keys = (
        "EP_TDIC_TOKEN",
        "EP_LIVE_START_TIME",
        "EP_LIVE_END_TIME",
        "EP_LIVE_EXPECTED_ID",
    )
    if any(not os.getenv(key) for key in keys):
        pytest.skip(
            "requires an authorized TDIC token, window, and SO ID approved for archive queries"
        )

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "ep_mcp",
                "--ep-mode",
                "live",
                "--archive-mode",
                "live",
                "--ep-timeout",
                "25",
                "--archive-timeout",
                "30",
            ],
            env={key: os.environ[key] for key in keys[:-1]},
            cwd=tmp_path,
        )
        with (tmp_path / "server-stderr.jsonl").open("w") as stderr:
            async with (
                stdio_client(params, errlog=stderr) as (reader, writer),
                ClientSession(
                    reader, writer, read_timeout_seconds=timedelta(seconds=90)
                ) as client,
            ):
                await client.initialize()
                tool = next(
                    tool
                    for tool in (await client.list_tools()).tools
                    if tool.name == "vet_ep_candidate"
                )
                reply = await client.call_tool(
                    tool.name, {"candidate_id": os.environ["EP_LIVE_EXPECTED_ID"]}
                )
                assert not reply.isError, (
                    "The authorized investigation returned a tool error."
                )
                body = reply.structuredContent
                Draft202012Validator(tool.outputSchema).validate(body)
                assert body["ep_mode"] == body["archive_mode"] == "live"
                assert body["status"] in {"ok", "partial"} and not body["synthetic"]
                assert body["details"], (
                    "The authorized SO ID returned no dossier reference."
                )
                (resource,) = (
                    await client.read_resource(AnyUrl(body["details"]["uri"]))
                ).contents
                assert (
                    hashlib.sha256(resource.text.encode()).hexdigest()
                    == body["result"]["dossier_sha256"]
                )
                dossier = CandidateDossier.model_validate_json(resource.text)
                assert dossier.workflow_version == "ep-investigation-v1"
                observation = dossier.association.observation
                assert observation.identity.id == os.environ["EP_LIVE_EXPECTED_ID"]
                assert (
                    observation.provenance.api is not None
                    and observation.provenance.api.response_sha256
                )
                assert dossier.association.region is not None, (
                    "Select a usable localized SO for live acceptance."
                )
                assert dossier.history is not None and dossier.hypotheses
                outcomes = body["provider_outcomes"]
                assert {entry["outcome"]["provider"] for entry in outcomes} >= {
                    "SIMBAD",
                    "NED",
                    "Gaia",
                    "ROSAT",
                    "eROSITA",
                    "HiLIGT",
                    "GCN Circulars",
                }

    asyncio.run(run())
