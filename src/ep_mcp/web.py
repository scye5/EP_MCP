"""Run the EP candidate vetting service as a web page and Streamable HTTP MCP.

Two entry points share one read-only fixture service:

* ``/`` and ``/api/*`` serve a self-contained demonstration page and JSON API.
* ``/mcp`` speaks MCP Streamable HTTP, so MCP platforms and clients that
  support remote HTTP servers can connect without a local stdio process.

The default mode is the bundled fixture dataset and is not live EP data.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import uvicorn
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server
from ep_mcp.services.rule_engine import load_rules
from ep_mcp.services.screening import FixtureScreeningRepository
from ep_mcp.tools.schemas import ScreenInput
from ep_mcp.web_ui import INDEX_HTML

LOGGER = logging.getLogger(__name__)

MAX_BODY_BYTES = 64_000


def _server_version() -> str:
    try:
        return version("ep-mcp-server")
    except PackageNotFoundError:
        return "development"


async def _list_tools(config: ServerConfig) -> list[dict[str, Any]]:
    """List tools through a real in-process MCP session."""
    async with (
        open_server(config) as server,
        create_connected_server_and_client_session(server) as client,
    ):
        listed = await client.list_tools()
    return [
        {
            "name": tool.name,
            "description": tool.description or "",
            "input_schema": tool.inputSchema,
        }
        for tool in listed.tools
    ]


async def _screen(config: ServerConfig, arguments: dict[str, Any]) -> dict[str, Any]:
    """Call ``screen_ep_candidates`` through MCP and join dossier metadata."""
    stored: dict[str, Any] = {}
    async with (
        open_server(config) as server,
        create_connected_server_and_client_session(server) as client,
    ):
        reply = await client.call_tool("screen_ep_candidates", arguments)
        body = reply.structuredContent
        if isinstance(body, dict) and body.get("status") == "ok":
            details = body.get("details")
            if isinstance(details, dict):
                uri = details.get("uri")
                if isinstance(uri, str) and uri:
                    contents = (await client.read_resource(AnyUrl(uri))).contents
                    text = getattr(contents[0], "text", None) if contents else None
                    if isinstance(text, str):
                        parsed = json.loads(text)
                        if isinstance(parsed, dict):
                            stored = parsed
        is_error = reply.isError
    if not isinstance(body, dict):
        raise RuntimeError("screen_ep_candidates returned no structured content")
    status = body.get("status")
    if status == "invalid_input":
        warnings = body.get("warnings")
        messages = [str(item) for item in warnings] if isinstance(warnings, list) else []
        raise InvalidScreenInput(messages)
    if is_error or status != "ok":
        raise RuntimeError(f"screen_ep_candidates status={status}")
    result = body.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("screen_ep_candidates returned no result")
    dossiers: dict[str, dict[str, Any]] = {}
    for dossier in stored.get("dossiers", []):
        if not isinstance(dossier, dict):
            continue
        candidate = dossier.get("candidate")
        if isinstance(candidate, dict):
            candidate_id = candidate.get("candidate_id")
            if isinstance(candidate_id, str):
                dossiers[candidate_id] = dossier
    rows: list[dict[str, Any]] = []
    for row in result.get("rows", []):
        item = dict(row)
        dossier = dossiers.get(str(item.get("candidate_id")))
        crossmatch = dossier.get("crossmatch") if dossier else None
        if isinstance(crossmatch, dict):
            item["crossmatch_decision"] = crossmatch.get("decision")
            item["p_chance"] = crossmatch.get("p_chance")
            item["p_id_best"] = crossmatch.get("p_id_best")
        else:
            item["crossmatch_decision"] = None
            item["p_chance"] = None
            item["p_id_best"] = None
        rows.append(item)
    return {
        "status": "ok",
        "dataset_id": result.get("dataset_id"),
        "rules_version": result.get("rules_version"),
        "synthetic": result.get("synthetic"),
        "total_candidates": result.get("total_candidates"),
        "returned": result.get("returned"),
        "label_counts": result.get("label_counts", {}),
        "rows": rows,
        "warnings": body.get("warnings", []),
    }


class InvalidScreenInput(ValueError):
    """The screening tool rejected the request arguments as invalid input."""

    def __init__(self, messages: list[str]) -> None:
        super().__init__("；".join(messages) or "invalid input")
        self.messages = messages


def _screen_arguments(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")
    model = ScreenInput.model_validate(payload)
    return model.model_dump(exclude_none=True)


def _validation_details(exc: ValidationError) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for error in exc.errors():
        details.append(
            {
                "field": ".".join(str(part) for part in error["loc"]),
                "message": error["msg"],
            }
        )
    return details


class _McpEndpoint:
    """ASGI adapter that forwards ``/mcp`` to the session manager."""

    def __init__(self) -> None:
        self.manager: StreamableHTTPSessionManager | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.manager is None:
            response = JSONResponse({"status": "unavailable"}, status_code=503)
            await response(scope, receive, send)
            return
        await self.manager.handle_request(scope, receive, send)


def create_app(config: ServerConfig | None = None) -> Starlette:
    """Create the Starlette application with the MCP session manager."""
    resolved = config or ServerConfig()
    tools_cache: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    mcp_endpoint = _McpEndpoint()
    endpoint = mcp_endpoint

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with open_server(resolved, single_connection=False) as server:
            manager = StreamableHTTPSessionManager(app=server)
            endpoint.manager = manager
            try:
                async with manager.run():
                    listed_tools = await _list_tools(resolved)
                    repository = FixtureScreeningRepository.bundled()
                    rules = load_rules()
                    tools_cache.clear()
                    tools_cache.extend(listed_tools)
                    meta.clear()
                    meta.update(
                        {
                            "service": "ep-mcp-web",
                            "server_version": _server_version(),
                            "transport": "streamable-http",
                            "mcp_endpoint": "/mcp",
                            "mode": "fixture",
                            "ep_mode": resolved.ep_mode,
                            "archive_mode": resolved.archive_mode,
                            "synthetic": True,
                            "read_only": True,
                            "tool_count": len(listed_tools),
                            "dataset_id": repository.dataset_id,
                            "dataset_version": repository.dataset.version,
                            "rules_version": rules.version,
                            "case_count": len(repository.dataset.cases),
                        }
                    )
                    yield
            finally:
                endpoint.manager = None

    async def index(_: Request) -> Response:
        return HTMLResponse(INDEX_HTML, headers={"Cache-Control": "no-store"})

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    async def api_meta(_: Request) -> JSONResponse:
        return JSONResponse(meta)

    async def api_tools(_: Request) -> JSONResponse:
        return JSONResponse({"count": len(tools_cache), "tools": tools_cache})

    async def api_screen(request: Request) -> JSONResponse:
        raw = await request.body()
        if len(raw) > MAX_BODY_BYTES:
            return JSONResponse(
                {"status": "error", "error": "请求体过大"}, status_code=413
            )
        payload: Any = {}
        if raw.strip():
            try:
                payload = json.loads(raw)
            except ValueError:
                return JSONResponse(
                    {"status": "error", "error": "请求体不是合法 JSON"},
                    status_code=400,
                )
        try:
            arguments = _screen_arguments(payload)
        except ValidationError as exc:
            return JSONResponse(
                {
                    "status": "error",
                    "error": "invalid_input",
                    "details": _validation_details(exc),
                },
                status_code=400,
            )
        except ValueError as exc:
            return JSONResponse(
                {"status": "error", "error": str(exc)}, status_code=400
            )
        try:
            body = await _screen(resolved, arguments)
        except InvalidScreenInput as exc:
            return JSONResponse(
                {
                    "status": "error",
                    "error": "invalid_input",
                    "details": exc.messages,
                },
                status_code=400,
            )
        except Exception:
            LOGGER.exception("web_screen_request_failed")
            return JSONResponse(
                {"status": "error", "error": "筛选服务暂不可用"},
                status_code=502,
            )
        return JSONResponse(body)

    routes = [
        Route("/", index, methods=["GET"]),
        Route("/healthz", healthz, methods=["GET"]),
        Route("/api/meta", api_meta, methods=["GET"]),
        Route("/api/tools", api_tools, methods=["GET"]),
        Route("/api/screen", api_screen, methods=["POST"]),
        Route("/mcp", endpoint),
    ]
    return Starlette(debug=False, routes=routes, lifespan=lifespan)


def _env_port() -> int:
    try:
        return int(os.getenv("PORT", "8000"))
    except ValueError:
        return 8000


def _default_host() -> str:
    explicit = os.getenv("EP_WEB_HOST")
    if explicit:
        return explicit
    return "0.0.0.0" if os.getenv("PORT") else "127.0.0.1"


def main(argv: list[str] | None = None) -> int:
    """Serve the web page and Streamable HTTP MCP endpoint."""
    parser = argparse.ArgumentParser(
        prog="ep-mcp-web",
        description="EP candidate vetting web page and Streamable HTTP MCP entry (fixture mode).",
    )
    parser.add_argument(
        "--host",
        default=_default_host(),
        help=(
            "Bind address; defaults to EP_WEB_HOST, 0.0.0.0 when PORT is set "
            "(container or hosting platform), otherwise 127.0.0.1."
        ),
    )
    parser.add_argument("--port", type=int, default=_env_port(), help="Listen port.")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = create_app(ServerConfig())
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
