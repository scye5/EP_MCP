"""Check tutorial candidate tools against the documented EP Swagger responses."""

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.adapters.ep_auth import EPCredential, take_ep_credential
from ep_mcp.config import ServerConfig
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.ep_coverage import CoveragePage
from ep_mcp.server import open_server
from ep_mcp.services.coordinates import transform

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://ep.bao.ac.cn"
COVERAGE = "/ep/api/science/coverage/query"
NAVIGATION = "/ep/api/datacenter/obsevation_data/wxt_observation_detail/"
MANIFEST = "/ep/api/science/observations/{instrument}/{obs_id}/products"
CANDIDATES = "/ep/data_center/api/wxt_source_candidates_by_time"
FXT = "/ep/data_center/api/fxt_observations_by_position"


async def read_json(
    client: httpx.AsyncClient, method: str, path: str, **kwargs: Any
) -> tuple[int, Any]:
    """Read bounded Swagger metadata only. Keep credentials and private rows out of output."""
    async with client.stream(method, path, **kwargs) as response:
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > 8_000_000:
                raise ValueError(
                    f"EP response exceeded the metadata limit for {method} {path}"
                )
        return response.status_code, json.loads(body)


async def call(
    client: ClientSession, tool: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    reply = await client.call_tool(tool, arguments)
    envelope = reply.structuredContent or {}
    if envelope.get("synthetic") is not False:
        raise ValueError(f"{tool} must supply a real EP result")
    result = envelope.get("result")
    if result is None and envelope.get("details"):
        (resource,) = (
            await client.read_resource(AnyUrl(envelope["details"]["uri"]))
        ).contents
        result = json.loads(resource.text)
    return result or {}


def verdict(
    candidate_id: str, name: str, *, parity: bool, complete: bool, detail: str
) -> bool:
    status = "PASS" if parity and complete else "BLOCKED" if parity else "FAIL"
    print(f"{candidate_id} {name} {status} {detail}", flush=True)
    return parity and complete


async def direct_checks(
    http: httpx.AsyncClient,
    row: dict[str, Any],
    source: dict[str, Any],
    credential: EPCredential | None,
) -> tuple[dict[str, tuple[int, Any]], dict[str, Any]]:
    """Collect direct responses before invoking the corresponding MCP tools."""
    fk5 = EquatorialPosition(
        ra_deg=float(row["ra"]), dec_deg=float(row["dec"]), frame="FK5_J2000"
    )
    icrs = transform(fk5, "ICRS")
    position = {"ra_deg": icrs.ra_deg, "dec_deg": icrs.dec_deg}
    epoch = datetime.fromisoformat(row["obs_time"]).replace(tzinfo=UTC)
    start, end = [epoch + timedelta(minutes=m) for m in (-5, 5)]
    window = {"start_time": start.isoformat(), "end_time": end.isoformat()}
    coverage = dict(**position, **window, instrument="WXT")
    obs = dict(instrument="WXT", obs_id=source["obs_id"], detnam=source["detnam"])
    product = dict(
        **obs, version=source["version"], level=3, product_type="LC", page_size=20
    )
    cone = {"center": fk5.model_dump(mode="json"), "radius": 0.1, "unit": "deg"}
    headers = {"tdic-token": credential.token.get_secret_value()} if credential else {}
    raw = {
        "coverage": await read_json(http, "POST", COVERAGE, json=coverage),
        "fxt_public": await read_json(
            http, "POST", COVERAGE, json=coverage | {"instrument": "FXT"}
        ),
        "fxt": await read_json(
            http,
            "GET",
            FXT,
            headers=headers,
            params={
                "ra": fk5.ra_deg,
                "dec": fk5.dec_deg,
                "limit": 100,
                "radius_arcsec": 60,
            },
        ),
        "navigation": await read_json(
            http, "GET", NAVIGATION, params={k: obs[k] for k in ("obs_id", "detnam")}
        ),
        "product": await read_json(
            http,
            "GET",
            MANIFEST.format(**obs),
            params={
                key: value
                for key, value in product.items()
                if key not in ("instrument", "obs_id")
            },
        ),
        "candidates": await read_json(
            http,
            "GET",
            CANDIDATES,
            headers=headers,
            params={
                "ra": fk5.ra_deg,
                "dec": fk5.dec_deg,
                "radius": 0.1,
                "start_time": start.replace(tzinfo=None).isoformat(),
                "end_time": end.replace(tzinfo=None).isoformat(),
            },
        ),
    }
    arguments = {
        "coverage": coverage,
        "fxt_public": {
            "position": dict(**position, frame="ICRS"),
            "window": {"start": start.isoformat(), "end": end.isoformat()},
        },
        "fxt": {
            "position": fk5.model_dump(mode="json"),
            "limit": 100,
            "radius_arcsec": 60,
        },
        "navigation": obs,
        "product": product,
        "candidates": {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "cone": cone,
        },
    }
    return raw, arguments


async def compare(
    client: ClientSession,
    row: dict[str, Any],
    names: set[str],
    raw: dict[str, tuple[int, Any]],
    args: dict[str, Any],
    fields: dict[str, Any],
    *,
    credential_available: bool,
) -> list[bool]:
    candidate_id = row["id"]
    resource = args["navigation"]
    results = []

    for key, tool in (
        ("coverage", "check_ep_coverage"),
        ("fxt_public", "search_fxt_observations"),
    ):
        code, body = raw[key]
        result = await call(client, tool, args[key])
        lookup = result.get("coverage") or {}
        if key == "fxt_public":
            lookup = lookup.get("coverage") or {}
        page = CoveragePage.model_validate(body) if code == 200 else None
        parity = page is not None and lookup == page.model_dump(mode="json")
        complete = bool(page and page.result_complete and not page.page.has_more)
        if key == "coverage":
            complete = complete and any(
                window.obs_id == resource["obs_id"]
                and window.detnam == resource["detnam"]
                for window in page.items
            )
        results.append(
            verdict(
                candidate_id,
                f"{tool}/{key}",
                parity=parity,
                complete=complete,
                detail=f"Swagger HTTP {code}, {lookup.get('coverage_status')}",
            )
        )

    code, body = raw["fxt"]
    fxt = await call(client, "search_fxt_observations", args["fxt"])
    if code == 200 and body.get("status") == "success":
        direct = body["data"]
        projected = fxt.get("observations") or {}
        matching = all(
            projected.get(key) == direct[key]
            for key in (
                "count",
                "total",
                "observation_count",
                "total_observations",
                "truncated",
            )
        )
        keys = ("obs_id", "detnam", "version", "obs_start", "obs_end", "exp_time")
        matching = matching and [
            tuple(item.get(k) for k in keys) for item in projected.get("pointings", [])
        ] == [tuple(item.get(k) for k in keys) for item in direct["items"]]
        complete = (
            matching
            and not direct["truncated"]
            and not projected["unclassified_records"]
        )
    else:
        matching = fxt.get("status") in {
            "missing_credential",
            "access_denied",
            "invalid_credential",
        }
        complete = False
    results.append(
        verdict(
            candidate_id,
            "search_fxt_observations/archive",
            parity=matching,
            complete=complete,
            detail=f"Swagger HTTP {code}, MCP {fxt.get('status')}",
        )
    )

    code, body = raw["navigation"]
    obs = await call(client, "get_ep_observation", resource)
    mapped = obs.get("navigation")
    matching = (
        code == 200
        and mapped == body
        and str(body["latest_version"]) in body["all_versions"]
    )
    results.append(
        verdict(
            candidate_id,
            "get_ep_observation",
            parity=matching,
            complete=bool(obs.get("complete_metadata_available")),
            detail=f"Swagger HTTP {code}, latest={body.get('latest_version')}",
        )
    )

    code, body = raw["product"]
    product = await call(client, "get_data_product_reference", args["product"])
    manifest = product.get("manifest") or {}
    if code == 200:
        meta = (
            "obs_id",
            "instrument",
            "detnam",
            "version",
            "product_type",
            "level",
            "filename",
            "checksum",
            "size_bytes",
            "mime_type",
            "archive_version",
        )
        expected = [{k: item.get(k) for k in meta} for item in body["items"]]
        actual = [{k: item.get(k) for k in meta} for item in manifest.get("items", [])]
        parity = (
            expected == actual
            and all(
                manifest.get(k) == body[k] for k in ("access_scope", "result_complete")
            )
            and manifest["page"]["has_more"] == body["page"]["has_more"]
        )
        complete = parity and bool(expected) and body["result_complete"]
    else:
        parity = code == product.get("upstream_status") and not manifest
        complete = False
    results.append(
        verdict(
            candidate_id,
            "get_data_product_reference",
            parity=parity,
            complete=complete,
            detail=f"Swagger HTTP {code}",
        )
    )

    code, body = raw["candidates"]
    discovery = await call(client, "list_ep_transient_candidates", args["candidates"])
    if code == 200 and isinstance(body, list):
        expected = [item for item in body if str(item.get("id")) == candidate_id]
        actual = [
            item
            for item in discovery.get("items") or []
            if str(item["identity"]["id"]) == candidate_id
        ]
        parity = discovery.get("returned_count") == len(body) and [
            item["quick_tool_fields"] for item in actual
        ] == [{k: item[k] for k in fields if k in item} for item in expected]
        complete = (
            parity
            and len(expected) == 1
            and not actual[0]["quarantined"]
            and actual[0]["identity"]["obs_id"] == resource["obs_id"]
            and actual[0]["detnam"] == resource["detnam"]
        )
    else:
        parity = discovery.get("access_state") != "available" and (
            not credential_available or code == discovery.get("upstream_status")
        )
        complete = False
    results.append(
        verdict(
            candidate_id,
            "list_ep_transient_candidates",
            parity=parity,
            complete=complete,
            detail=f"Swagger HTTP {code}",
        )
    )

    for name in ("search_ep_alerts", "get_ep_alerts", "get_ep_observation_plan"):
        detail = "no verified Swagger operation"
        if name in names:
            detail = (
                "registered tool requires a verified Swagger response for acceptance"
            )
        results.append(
            verdict(candidate_id, name, parity=True, complete=False, detail=detail)
        )
    return results


async def probe(export: Path) -> int:
    rows = json.loads((ROOT / "docs/examples/candidates.json").read_bytes())["records"]
    native = json.loads(export.read_bytes())
    if native["context"]["synthetic"] is not False:
        raise ValueError("A real processed export is required")
    by_id = {str(source["id"]): source for source in native["records"]}
    credential = take_ep_credential()
    async with httpx.AsyncClient(base_url=ORIGIN, timeout=15, trust_env=False) as http:
        status, swagger = await read_json(http, "GET", "/ep/openapi/openapi.json")
        if status != 200 or any(
            method not in swagger["paths"].get(path, {})
            for method, path in (
                ("post", COVERAGE),
                ("get", NAVIGATION),
                ("get", MANIFEST),
                ("get", FXT),
                ("get", CANDIDATES),
            )
        ):
            raise ValueError(
                "Could not confirm the required operations in the EP Swagger contract"
            )
        fields = swagger["components"]["schemas"]["NotebookQuickToolSO"]["properties"]
        checks = {
            row["id"]: await direct_checks(http, row, by_id[row["id"]], credential)
            for row in rows
        }

    cfg = ServerConfig(
        archive_mode="offline",
        ep_coverage_mode="live",
        ep_product_mode="live",
        ep_observation_mode="live",
        ep_candidate_discovery_live=True,
    )
    results = []
    async with (
        open_server(cfg, credential=credential) as server,
        create_connected_server_and_client_session(server) as client,
    ):
        names = {tool.name for tool in (await client.list_tools()).tools}
        for row in rows:
            raw, args = checks[row["id"]]
            results.extend(
                await compare(
                    client,
                    row,
                    names,
                    raw,
                    args,
                    fields,
                    credential_available=credential is not None,
                )
            )
    print(f"{sum(results)}/{len(results)} acceptance subchecks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    raise SystemExit(asyncio.run(probe(parser.parse_args().export)))
