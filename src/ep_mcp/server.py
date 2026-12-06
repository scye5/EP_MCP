"""Run the EP candidate vetting service over MCP stdio."""

import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from ep_mcp.adapters.ep import (
    EmptyEPProvider,
    EPProvider,
    FixtureEPProvider,
    OfflineEPProvider,
)
from ep_mcp.adapters.ep_auth import (
    EPCredential,
    InvalidLocalEPSecret,
    take_ep_credential,
)
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import LiveEPError, LiveEPProvider, live_ep_availability
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.config import ConfigurationError, EPMode, ServerConfig, parse_config
from ep_mcp.models.ep_api import LiveEPAvailability
from ep_mcp.repositories.results import ResultStore
from ep_mcp.services.candidate_investigation import CandidateInvestigationService
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.tools.operations import Operations
from ep_mcp.tools.registration import LiveToolAccess, Publication, register_tools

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
    *,
    credential: EPCredential | None = None,
    invalid_local_secret: bool = False,
) -> AsyncIterator[Server[object, types.ClientRequest]]:
    """Build a server for one stdio connection and its own local credential."""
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
        ep: EPProvider = EmptyEPProvider()
        local_snapshot = False
        synthetic_ep = False
        local_mode: EPMode = "offline" if config.ep_mode == "live" else config.ep_mode
        try:
            local: OfflineEPProvider | None = None
            if config.ep_mode == "fixture":
                local = FixtureEPProvider(resolver)
            elif config.offline_record_path is not None:
                local = OfflineEPProvider(config.offline_record_path, resolver)
            if local is not None:
                ep, local_snapshot, synthetic_ep = local, True, local.context.synthetic
        except (ValueError, OSError) as exc:
            if config.ep_mode != "live":
                raise ConfigurationError(
                    "Could not load the configured EP JSON export."
                ) from exc

        live: LiveEPProvider | None = None
        state: LiveEPAvailability = "disabled"
        if config.ep_mode == "live":
            assert config.ep_query is not None
            state = (
                "invalid_credential" if invalid_local_secret else "missing_credential"
            )
            if credential is not None:
                try:
                    live = await stack.enter_async_context(
                        LiveEPProvider(
                            resolver,
                            config.ep_query,
                            credential.token,
                            expires_at=credential.expires_at,
                            policy=HttpPolicy(
                                total_seconds=config.ep_timeout,
                                max_bytes=8_000_000,
                                retries=1,
                            ),
                        )
                    )
                except LiveEPError as exc:
                    state = live_ep_availability(exc)
        else:
            credential = None
        archives = await open_archives(config, stack)
        results = ResultStore()
        stack.callback(results.clear)
        live_access = None
        if live is not None:
            protected_results = ResultStore()
            live_access = LiveToolAccess(
                live,
                Operations(
                    CandidateInvestigationService(
                        live, resolver, archives, config.archive_mode == "fixture"
                    ),
                    protected_results,
                ),
                Publication(
                    config, protected_results, live.context.synthetic, secret=credential
                ),
            )
            stack.callback(protected_results.clear)

        claimed = False

        @asynccontextmanager
        async def connection(
            _: Server[object, types.ClientRequest],
        ) -> AsyncIterator[object]:
            nonlocal claimed
            if claimed:
                raise RuntimeError("An EP server is bound to a single stdio connection.")
            claimed = True
            try:
                yield None
            finally:
                results.clear()
                if live_access is not None:
                    live_access.publication.store.clear()
                    await live_access.provider.__aexit__()

        try:
            server_version = version("ep-mcp-server")
        except PackageNotFoundError:
            server_version = "development"
        server: Server[object, types.ClientRequest] = Server(
            "ep-mcp",
            version=server_version,
            lifespan=connection,
            instructions=(
                "Read-only processed Einstein Probe vetting. Preserve synthetic labels, scientific "
                "assumptions and provider outcomes. Read capability availability at ep://capabilities "
                "and detailed JSON at the returned result URI."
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
            Publication(config, results, synthetic_ep, local_mode, secret=credential),
            live=live_access,
            unavailable=state,
            local_snapshot=local_snapshot,
            secret=credential,
        )
        yield server


async def serve_stdio(
    config: ServerConfig,
    *,
    credential: EPCredential | None = None,
    invalid_local_secret: bool = False,
) -> None:
    async with open_server(
        config, credential=credential, invalid_local_secret=invalid_local_secret
    ) as server:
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
        config = parse_config(argv)
        credential = None
        invalid_local_secret = False
        if config.ep_mode == "live":
            try:
                credential = take_ep_credential()
            except InvalidLocalEPSecret:
                invalid_local_secret = True
        asyncio.run(
            serve_stdio(
                config, credential=credential, invalid_local_secret=invalid_local_secret
            )
        )
    except ConfigurationError as exc:
        LOGGER.error("startup_configuration_error", extra={"reason": str(exc)})
        return 2
    except KeyboardInterrupt:
        return 0
    except Exception:
        LOGGER.error("server_execution_error")
        return 1
    return 0
