"""Run Demo B: assemble a source-context / coordination package via MCP tools.

The script starts the read-only EP MCP server in its bundled fixture mode
(``ep_mode=fixture``, ``archive_mode=fixture``) and calls the tools an Agent
would use for Demo B: candidate listing, structured event metadata, counterpart
context, historical X-ray constraints, GCN context, FXT follow-up observations
and public EP coverage. Every returned record is a synthetic fixture replay,
not live EP or archive data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.shared.memory import create_connected_server_and_client_session

from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "benchmarks" / "demo_b" / "context_package.json"
FIXTURE_SOURCE_ID = 1
FIXTURE_RADIUS_ARCSEC = 90
FIXTURE_WINDOW = {
    "start_time": "2026-01-01T00:00:00Z",
    "end_time": "2026-01-01T00:10:00Z",
}


async def _call(
    client: ClientSession, tool: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    reply = await client.call_tool(tool, arguments)
    body = reply.structuredContent or {}
    return {
        "tool": tool,
        "arguments": arguments,
        "is_error": reply.isError,
        "status": body.get("status"),
        "synthetic": body.get("synthetic"),
        "result": body.get("result"),
        "warnings": list(body.get("warnings") or []),
    }


def _providers(queries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "provider": (query.get("outcome") or {}).get("provider"),
            "status": (query.get("outcome") or {}).get("status"),
            "items": len(query.get("items") or []),
        }
        for query in queries
    ]


async def build_context_package(candidate_id: str = "SIM-001") -> dict[str, Any]:
    """Call the MCP tool chain and return the assembled Demo B package."""
    async with (
        open_server(ServerConfig(ep_mode="fixture", archive_mode="fixture")) as server,
        create_connected_server_and_client_session(server) as client,
    ):
        calls: list[dict[str, Any]] = []

        async def call(tool: str, arguments: dict[str, Any]) -> Any:
            record = await _call(client, tool, arguments)
            calls.append(record)
            if record["is_error"] or record["status"] not in ("ok", "partial"):
                raise RuntimeError(
                    f"{tool} failed: status={record['status']} warnings={record['warnings']}"
                )
            return record["result"]

        listed = await call("list_ep_candidates", {"limit": 2})
        available = [item["identity"]["id"] for item in (listed or {}).get("items", [])]
        if candidate_id not in available:
            raise RuntimeError(
                f"{candidate_id} is not available in the fixture candidate list: {available}"
            )

        candidate_raw = await call("get_ep_candidate", {"candidate_id": candidate_id})
        location = candidate_raw["localization"]
        candidate = {
            "candidate_id": candidate_raw["identity"]["id"],
            "source_id": candidate_raw["identity"]["source_id"],
            "obs_id": candidate_raw["identity"]["obs_id"],
            "ra_deg": location["ra"],
            "dec_deg": location["dec"],
            "pos_err_arcmin": location["pos_err"],
            "reported_radius_arcsec": location["reported_radius_arcsec"]["value"],
            "adopted_radius_arcsec": location["radius_arcsec"]["value"],
            "obs_time": candidate_raw["timing"]["obs_time"],
            "exp_time_s": candidate_raw["timing"]["exp_time"],
            "flux": candidate_raw["photometry"]["flux"],
            "provenance": {
                "evidence_id": candidate_raw["provenance"]["evidence_id"],
                "release": (candidate_raw["provenance"].get("context") or {}).get(
                    "release"
                ),
                "synthetic": (candidate_raw["provenance"].get("context") or {}).get(
                    "synthetic"
                ),
            },
        }
        position = {
            "ra_deg": location["ra"],
            "dec_deg": location["dec"],
            "frame": "FK5_J2000",
        }

        catalog_raw = await call(
            "search_catalog_counterparts", {"candidate_id": candidate_id}
        )
        counterparts = [
            {
                "identifiers": alternative.get("identifiers") or [],
                "measurement_count": len(alternative.get("measurements") or []),
            }
            for alternative in catalog_raw.get("alternatives", [])
        ]
        counterpart_context = {
            "methodology": catalog_raw.get("methodology"),
            "ep_sigma_arcsec": catalog_raw.get("ep_sigma_arcsec"),
            "counterpart_count": len(counterparts),
            "counterparts": counterparts,
            "providers": _providers(catalog_raw.get("queries") or []),
        }

        xray_raw = await call(
            "search_xray_counterparts",
            {"position": position, "radius_arcsec": FIXTURE_RADIUS_ARCSEC},
        )
        xray_surveys = {
            "radius_arcsec": FIXTURE_RADIUS_ARCSEC,
            "providers": _providers(xray_raw.get("queries") or []),
        }

        history_raw = await call(
            "get_historical_xray_constraints",
            {"position": position, "radius_arcsec": FIXTURE_RADIUS_ARCSEC},
        )
        historical_xray = {
            "methodology": history_raw.get("methodology"),
            "measurement_count": len(history_raw.get("measurements") or []),
            "groups": [
                {
                    "basis": group.get("basis"),
                    "key": group.get("key"),
                    "measurements": len(group.get("measurements") or []),
                }
                for group in history_raw.get("groups") or []
            ],
        }

        gcn_raw = await call("search_gcn_context", {"name": candidate_id})
        gcn_circulars = [
            {"name": item.get("name"), "event_type": item.get("event_type")}
            for query in gcn_raw.get("queries") or []
            for item in query.get("items") or []
        ]
        gcn_context = {
            "providers": _providers(gcn_raw.get("queries") or []),
            "circulars": gcn_circulars,
        }

        fxt_raw = await call(
            "search_fxt_observations", {"source_id": FIXTURE_SOURCE_ID}
        )
        observations = fxt_raw.get("observations") or {}
        fxt_followup = {
            "query_source_id": FIXTURE_SOURCE_ID,
            "match_type": observations.get("match_type"),
            "pointings": observations.get("pointings") or [],
            "source_measurements": observations.get("source_measurements") or [],
            "provenance": {
                "evidence_id": (fxt_raw.get("provenance") or {}).get("evidence_id"),
                "response_sha256": (fxt_raw.get("provenance") or {}).get(
                    "response_sha256"
                ),
            },
        }

        coverage_raw = await call(
            "check_ep_coverage",
            {
                "instrument": "FXT",
                "ra_deg": location["ra"],
                "dec_deg": location["dec"],
                **FIXTURE_WINDOW,
            },
        )
        coverage = coverage_raw.get("coverage") or {}
        ep_coverage = {
            "instrument": "FXT",
            "mode": "observed",
            "query_window": FIXTURE_WINDOW,
            "coverage_status": coverage.get("coverage_status"),
            "matched_observations": coverage.get("matched_observations"),
            "covered_wall_time_s": coverage.get("covered_wall_time_s"),
            "windows": [
                {
                    "obs_id": window.get("obs_id"),
                    "detnam": window.get("detnam"),
                    "start_time": window.get("start_time"),
                    "end_time": window.get("end_time"),
                }
                for window in coverage.get("items") or []
            ],
            "provenance": (coverage_raw.get("provenance") or {}).get("evidence_id"),
        }

        return {
            "demo": "demo-b-source-context",
            "title": "EP source context and coordination information package",
            "synthetic": True,
            "candidate_id": candidate_id,
            "context": {
                "candidate": candidate,
                "counterparts": counterpart_context,
                "xray_surveys": xray_surveys,
                "historical_xray": historical_xray,
                "gcn": gcn_context,
                "fxt_followup": fxt_followup,
                "ep_public_coverage": ep_coverage,
            },
            "handoff": {
                "position": position,
                "reported_radius_arcsec": candidate["reported_radius_arcsec"],
                "adopted_radius_arcsec": candidate["adopted_radius_arcsec"],
                "epoch": candidate["obs_time"],
            },
            "tool_calls": [
                {
                    "tool": record["tool"],
                    "status": record["status"],
                    "synthetic": record["synthetic"],
                }
                for record in calls
            ],
            "limitations": [
                "All records are synthetic fixture replays from the bundled EP MCP snapshot.",
                "Coverage uses observed public archive geometry; future planned windows are not provided by this fixture.",
                "The FXT follow-up query uses fixture capture source_id=1 and is not tied to this candidate's source_id.",
                "Counterpart and history context are synthetic placeholders, not NADC live MCP results.",
            ],
        }


def _markdown(package: dict[str, Any]) -> str:
    context = package["context"]
    candidate = context["candidate"]
    coverage = context["ep_public_coverage"]
    lines = [
        "# Demo B source context package",
        "",
        f"- candidate: `{candidate['candidate_id']}` (synthetic fixture)",
        f"- position: RA {candidate['ra_deg']} deg, Dec {candidate['dec_deg']} deg",
        f"- reported radius: {candidate['reported_radius_arcsec']} arcsec; adopted radius: {candidate['adopted_radius_arcsec']} arcsec",
        f"- counterparts: {context['counterparts']['counterpart_count']}",
        f"- historical X-ray measurements: {context['historical_xray']['measurement_count']}",
        f"- GCN circulars: {len(context['gcn']['circulars'])}",
        f"- FXT follow-up source measurements: {len(context['fxt_followup']['source_measurements'])}",
        f"- public FXT coverage: {coverage['coverage_status']} ({coverage['covered_wall_time_s']} s covered)",
        "",
        "Tool calls: "
        + ", ".join(
            f"{record['tool']}={record['status']}" for record in package["tool_calls"]
        ),
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-id", default="SIM-001")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    package = asyncio.run(build_context_package(args.candidate_id))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(_markdown(package))
    print(f"saved {args.output}")


if __name__ == "__main__":
    main()
