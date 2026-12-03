"""Run the EP candidate vetting service over MCP stdio."""

import asyncio
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import SecretStr

from ep_mcp.adapters.ep import FixtureEPProvider, OfflineEPProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import LiveEPError, LiveEPProvider
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.config import ConfigurationError, ServerConfig, parse_config
from ep_mcp.repositories.results import ResultStore
from ep_mcp.services.candidate_investigation import CandidateInvestigationService
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.tools.operations import Operations
from ep_mcp.tools.registration import Publication, register_tools

LOGGER = logging.getLogger(__name__)


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
        }
        if record.name.startswith("ep_mcp"):
            entry["event"] = record.getMessage()
            for key in ("ep_mode", "archive_mode", "provider", "operation", "reason"):
                value = getattr(record, key, None)
                if isinstance(value, str):
                    entry[key] = value
        else:
            # Dependency messages can include requests, payloads or filesystem paths.
            entry["event"] = "dependency_diagnostic"
        return json.dumps(entry)


@asynccontextmanager
async def open_server(
    config: ServerConfig,
) -> AsyncIterator[Server[object, types.ClientRequest]]:
    """Set up local snapshots and close all entered provider contexts on exit."""
    defaults = config.scientific_defaults or files("ep_mcp.services").joinpath(
        "data/scientific_defaults.yaml"
    )
    try:
        resolver = MetadataResolver(defaults)
    except Exception as exc:
        raise ConfigurationError(
            "Could not load the scientific defaults policy."
        ) from exc
    async with AsyncExitStack() as stack:
        ep: LiveEPProvider | OfflineEPProvider
        if config.ep_mode == "live":
            assert config.ep_query is not None
            try:
                ep = await stack.enter_async_context(
                    LiveEPProvider(
                        resolver,
                        config.ep_query,
                        SecretStr(os.getenv("EP_TDIC_TOKEN", "")),
                        policy=HttpPolicy(
                            total_seconds=config.ep_timeout,
                            max_bytes=8_000_000,
                            retries=1,
                        ),
                    )
                )
            except LiveEPError as exc:
                raise ConfigurationError(str(exc)) from None
        else:
            try:
                if config.ep_mode == "fixture":
                    ep = FixtureEPProvider(resolver)
                else:
                    assert config.offline_record_path is not None
                    ep = OfflineEPProvider(config.offline_record_path, resolver)
            except (ValueError, OSError) as exc:
                raise ConfigurationError(
                    "Could not load the configured EP JSON export."
                ) from exc
        archives = await open_archives(config, stack)
        results = ResultStore()
        try:
            server_version = version("ep-mcp-server")
        except PackageNotFoundError:
            server_version = "development"
        server: Server[object, types.ClientRequest] = Server(
            "ep-mcp",
            version=server_version,
            instructions=(
                "Read-only processed Einstein Probe vetting. Preserve synthetic labels, scientific "
                "assumptions and provider outcomes. Read detailed JSON at the returned MCP resource URI."
            ),
        )
        register_tools(
            server,
            Operations(
                CandidateInvestigationService(
                    ep, resolver, archives, config.archive_mode == "fixture"
                ),
                results,
            ),
            Publication(config, results, ep.context.synthetic),
        )
        yield server


async def serve_stdio(config: ServerConfig) -> None:
    async with open_server(config) as server:
        LOGGER.info(
            "server_started",
            extra={"ep_mode": config.ep_mode, "archive_mode": config.archive_mode},
        )
        try:
            async with stdio_server() as (reader, writer):
                await server.run(reader, writer, server.create_initialization_options())
        finally:
            LOGGER.info("server_stopping")


def main(argv: list[str] | None = None) -> int:
    """Console entry point, with stdio framing and diagnostics on separate streams."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonLogFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    logging.getLogger("mcp").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        asyncio.run(serve_stdio(parse_config(argv)))
    except ConfigurationError as exc:
        LOGGER.error("startup_configuration_error", extra={"reason": str(exc)})
        return 2
    except KeyboardInterrupt:
        return 0
    except Exception:
        LOGGER.error("server_execution_error")
        return 1
    return 0
