"""Run the EP candidate vetting service over MCP."""

import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from ep_mcp.access_audit import AuditSession
from ep_mcp.adapters.atel import ATelProvider
from ep_mcp.adapters.tdic_login import account_command, load_session
from ep_mcp.adapters.ep import (
    EmptyEPProvider,
    EPProvider,
    OfflineEPProvider,
)
from ep_mcp.adapters.ep_auth import (
    EPCredential,
    InvalidLocalEPSecret,
    take_ep_credential,
)
from ep_mcp.adapters.ep_coverage import (
    EPCoverageProvider,
    LiveEPCoverageProvider,
    OfflineEPCoverageProvider,
)
from ep_mcp.adapters.ep_manifest import LiveEPManifestProvider, OfflineEPManifestProvider
from ep_mcp.adapters.ep_observations import (
    FXTObservationProvider,
    LiveFXTObservationProvider,
    LiveWXTNavigationProvider,
    OfflineEPObservationProvider,
    WXTNavigationProvider,
)
from ep_mcp.adapters.epsa import EPSAProvider
from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.adapters.wxt_notices import WxtNoticeSnapshot
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import LiveEPError, LiveEPProvider, live_ep_availability
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.config import ConfigurationError, EPMode, ServerConfig, parse_config
from ep_mcp.models.ep_api import LiveEPAvailability
from ep_mcp.models.ep_observations import ObservationStatus
from ep_mcp.repositories.results import ResultStore
from ep_mcp.services.candidate_investigation import CandidateInvestigationService
from ep_mcp.services.ep_alerts import EPAlertLookupService
from ep_mcp.services.investigation import Investigation
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.product_manifest import (
    ProductManifestError,
    ProductManifestProvider,
    ProductManifestService,
)
from ep_mcp.services.screening import (
    ScreeningRepository,
    ScreeningService,
)
from ep_mcp.tools.operations import Operations
from ep_mcp.tools.registration import LiveToolAccess, Publication, ScienceTools, build_tools
from ep_mcp.tools.runtime import SessionRuntime

LOGGER = logging.getLogger(__name__)


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, str | float] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
        }
        if record.name.startswith("ep_mcp"):
            entry["event"] = record.getMessage()
            for key in ("ep_mode", "archive_mode", "provider", "operation", "reason", "release", "status",
                        "actor", "binding", "outcome"):
                value = getattr(record, key, None)
                if isinstance(value, str):
                    entry[key] = value
            for key in ("elapsed_seconds", "returned_count", "http_status"):
                value = getattr(record, key, None)
                if isinstance(value, (int, float)):
                    entry[key] = value
        else:
            # Dependency messages can include requests, payloads or filesystem paths.
            entry["event"] = "dependency_diagnostic"
        return json.dumps(entry)


@asynccontextmanager
async def _open_science(
    config: ServerConfig,
    *,
    credential: EPCredential | None = None,
    invalid_local_secret: bool = False,
    screening_repository: ScreeningRepository | None = None,
    shared_public_archives: Investigation | None = None,
) -> AsyncIterator[ScienceTools]:
    """Each mode pair owns fresh providers, caches and protected result stores."""
    bound_secret = credential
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
        if config.http_public_archives or (
            config.http_allow_live_ep and not config.personal_http and config.ep_mode != "live"
        ) or (not config.live_candidate_discovery and config.observation_mode != "live"):
            credential = None
        bindings = credential.binding_permissions if credential is not None else None
        wxt_allowed = bindings is None or bool(bindings & {"WXT_ACCESS", "TA_TOOLS"})
        fxt_allowed = bindings is None or bool(bindings & {"FXT_ACCESS", "FXT_VIEW"})
        coverage: EPCoverageProvider
        if config.coverage_mode == "live":
            coverage = await stack.enter_async_context(
                LiveEPCoverageProvider(
                    policy=HttpPolicy(
                        total_seconds=config.ep_timeout, max_bytes=128_000, retries=1
                    )
                )
            )
        else:
            try:
                coverage = OfflineEPCoverageProvider(
                    config.ep_coverage_export_path
                )
            except (OSError, ValueError) as exc:
                raise ConfigurationError("Could not load the EP coverage export.") from exc
        manifests: ProductManifestProvider
        if config.product_mode == "live":
            manifests = await stack.enter_async_context(
                LiveEPManifestProvider(timeout=config.ep_timeout)
            )
        else:
            try:
                manifests = OfflineEPManifestProvider(
                    config.ep_product_export_path
                )
            except (OSError, ValueError, ProductManifestError) as exc:
                raise ConfigurationError("Could not load the EP product manifest export.") from exc
        product_service = ProductManifestService(manifests)
        navigation: WXTNavigationProvider
        fxt_local: FXTObservationProvider | None = None
        fxt_live: LiveFXTObservationProvider | None = None
        fxt_unavailable: ObservationStatus = (
            "invalid_credential" if invalid_local_secret else "missing_credential"
        )
        if config.observation_mode == "live":
            navigation = await stack.enter_async_context(
                LiveWXTNavigationProvider(
                    policy=HttpPolicy(
                        total_seconds=config.ep_timeout, max_bytes=128_000, retries=1
                    )
                )
            )
            if credential is not None and fxt_allowed:
                try:
                    fxt_live = await stack.enter_async_context(
                        LiveFXTObservationProvider(
                            credential,
                            policy=HttpPolicy(
                                total_seconds=config.ep_timeout, max_bytes=8_000_000, retries=1
                            ),
                        )
                    )
                except LiveEPError:
                    fxt_unavailable = "access_denied"
        else:
            try:
                observations = OfflineEPObservationProvider(
                    config.ep_observation_export_path,
                )
            except (OSError, ValueError) as exc:
                raise ConfigurationError("Could not load the EP observation export.") from exc
            navigation = fxt_local = observations
        ep: EPProvider = EmptyEPProvider()
        local_snapshot = False
        synthetic_ep = False
        local_mode: EPMode = "offline" if config.ep_mode == "live" else config.ep_mode
        try:
            local: OfflineEPProvider | None = None
            if config.offline_record_path is not None:
                local = OfflineEPProvider(config.offline_record_path, resolver)
            if local is not None:
                ep, local_snapshot, synthetic_ep = local, True, local.context.synthetic
        except (ValueError, OSError) as exc:
            if config.ep_mode != "live":
                raise ConfigurationError(
                    "Could not load the configured EP JSON export."
                ) from exc

        if synthetic_ep or manifests.synthetic or navigation.synthetic or coverage.synthetic:
            raise ConfigurationError("Synthetic sources are disabled.")

        live: LiveEPProvider | None = None
        state: LiveEPAvailability = "disabled"
        candidate_policy = HttpPolicy(
            total_seconds=config.ep_timeout, max_bytes=8_000_000, retries=1
        )
        def pinned(provider: LiveEPProvider) -> LiveEPProvider:
            if credential is not None:
                provider.pin_account(credential.account_id)
                provider.restrict_permissions(credential.binding_permissions)
            return provider

        if config.ep_mode == "live" and config.ep_query is not None:
            state = (
                "invalid_credential" if invalid_local_secret else "missing_credential"
            )
            if credential is not None and wxt_allowed:
                try:
                    live = await stack.enter_async_context(
                        pinned(LiveEPProvider(
                            resolver,
                            config.ep_query,
                            credential.token,
                            expires_at=credential.expires_at,
                            policy=candidate_policy,
                        ))
                    )
                except LiveEPError as exc:
                    state = live_ep_availability(exc)
        discovery_provider = live
        discovery_state: LiveEPAvailability = "disabled"
        if config.live_candidate_discovery and discovery_provider is None:
            discovery_state = (
                "invalid_credential" if invalid_local_secret else "missing_credential"
            )
            if credential is not None and wxt_allowed:
                try:
                    discovery_provider = await stack.enter_async_context(
                        pinned(LiveEPProvider(
                            resolver,
                            None,
                            credential.token,
                            expires_at=credential.expires_at,
                            policy=candidate_policy,
                        ))
                    )
                except LiveEPError as exc:
                    discovery_state = live_ep_availability(exc)
        archives = (
            shared_public_archives
            if shared_public_archives is not None and config.http_public_archives
            and config.archive_mode == "live" and credential is None
            else await open_archives(config, stack)
        )
        alert_lookup = EPAlertLookupService()
        if config.ep_alerts_live or config.archive_mode == "live":
            alert_policy = HttpPolicy(
                total_seconds=min(config.archive_timeout, 15), max_bytes=500_000, retries=0
            )
            alert_lookup = EPAlertLookupService(
                await stack.enter_async_context(GcnProvider(policy=alert_policy)),
                await stack.enter_async_context(
                    ATelProvider(alert_policy, atelparser_python=config.atelparser_python)
                ),
            )
        results = ResultStore()
        stack.callback(results.clear)
        screening = (
            ScreeningService(screening_repository) if screening_repository is not None else None
        )
        operations = Operations(
            CandidateInvestigationService(ep, resolver, archives, False),
            results,
            coverage,
            product_service,
            navigation,
            fxt_local,
            fxt_unavailable,
            EPSAProvider(config.archive_timeout, config.archive_concurrency),
            candidate_discovery_state=discovery_state,
            alert_lookup=alert_lookup,
            screening=screening,
            wxt_notices=WxtNoticeSnapshot(config.ep_wxt_notices_path, synthetic=False)
            if config.ep_wxt_notices_path else None,
        )
        live_access = None
        if live is not None:
            protected_results = ResultStore()
            live_access = LiveToolAccess(
                live,
                replace(
                    operations,
                    investigation=CandidateInvestigationService(
                        live, resolver, archives, False
                    ),
                    results=protected_results,
                    candidate_discovery=live,
                    tdic_fxt=fxt_live,
                ),
                Publication(
                    config, protected_results, live.context.synthetic, secret=credential
                ),
            )
            stack.callback(protected_results.clear)
        discovery_access = live_access
        if discovery_provider is not None and live_access is None:
            discovery_results = ResultStore()
            discovery_access = LiveToolAccess(
                discovery_provider,
                replace(operations, candidate_discovery=discovery_provider),
                Publication(
                    config, discovery_results, discovery_provider.synthetic, secret=credential
                ),
            )
            stack.callback(discovery_results.clear)
        fxt_access = None
        if fxt_live is not None:
            fxt_results = ResultStore()
            fxt_access = LiveToolAccess(
                fxt_live,
                replace(operations, fxt_observations=fxt_live),
                Publication(config, fxt_results, fxt_live.synthetic, secret=credential),
            )
            stack.callback(fxt_results.clear)

        yield build_tools(
            operations,
            Publication(config, results, synthetic_ep, local_mode, secret=bound_secret),
            live=live_access,
            fxt=fxt_access,
            discovery=discovery_access,
            unavailable=state,
            local_snapshot=local_snapshot,
            secret=bound_secret,
        )


@asynccontextmanager
async def open_server(
    config: ServerConfig,
    *,
    credential: EPCredential | None = None,
    invalid_local_secret: bool = False,
    screening_repository: ScreeningRepository | None = None,
    single_connection: bool = True,
    shared_public_archives: Investigation | None = None,
    audit: AuditSession | None = None,
    oauth_origin: str | None = None,
) -> AsyncIterator[Server[object, types.ClientRequest]]:
    """Own a runtime for one MCP connection or a shared web application."""
    try:
        server_version = version("ep-mcp-server")
    except PackageNotFoundError:
        server_version = "development"

    @asynccontextmanager
    async def factory(
        mode_config: ServerConfig,
        *,
        credential: EPCredential | None = None,
        invalid_local_secret: bool = False,
    ) -> AsyncIterator[ScienceTools]:
        async with _open_science(
            mode_config,
            credential=credential,
            invalid_local_secret=invalid_local_secret,
            screening_repository=screening_repository,
            shared_public_archives=shared_public_archives,
        ) as tools:
            yield tools

    async with SessionRuntime(config, credential, invalid_local_secret, factory) as runtime:
        claimed = False

        @asynccontextmanager
        async def connection(_: Server[object, types.ClientRequest]) -> AsyncIterator[object]:
            nonlocal claimed
            if single_connection:
                if claimed:
                    raise RuntimeError("Each EP server accepts one connection.")
                claimed = True
            try:
                yield None
            finally:
                await runtime.close()

        server: Server[object, types.ClientRequest] = Server(
            "ep-mcp", version=server_version, lifespan=connection,
            instructions=(
                "Use get_runtime_config for session modes and permissions. Before changing modes, "
                "ask the user whether to clear or keep the current cache. Preserve provenance, "
                "assumptions and provider outcomes. For large results, use resources/read "
                "with details.transfer.first_uri and follow next_uri. Read details.uri for plain JSON."
                + (
                    " Public tools are available anonymously. To enable TDIC live mode, "
                    "use the client's built-in MCP OAuth login for this connection. "
                    f"Clients can also connect to {oauth_origin}/mcp/tdic to start OAuth. "
                    "Browser consent is required once per TDIC binding."
                    if oauth_origin and credential is None else ""
                )
            ),
        )
        runtime.register(server, audit=audit, oauth_origin=oauth_origin)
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
        args = sys.argv[1:] if argv is None else argv
        if args and args[0] in ("login", "logout"):
            return account_command(args)
        if args and args[0] in ("cloud-bind", "cloud-unbind", "cloud-key-digest"):
            from ep_mcp.cloud_login import cloud_command

            return cloud_command(args)
        config = parse_config(args)
        credential = None
        invalid_local_secret = False
        if not config.personal_http and not config.http_public_archives and (config.http_allow_live_ep or config.tdic_session or config.live_candidate_discovery or config.observation_mode == "live"):
            try:
                credential = take_ep_credential(discard=config.tdic_session)
                if config.tdic_session:
                    credential = load_session()
            except InvalidLocalEPSecret:
                invalid_local_secret = True
        if config.transport == "streamable-http":
            from ep_mcp.http_transport import serve_http

            asyncio.run(serve_http(config, credential=credential))
        else:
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
