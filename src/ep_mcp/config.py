"""Process configuration. Archive access and candidate access are independent."""

import argparse
import os
import re
from ipaddress import ip_network
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Never, Self
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, field_validator, model_validator

from ep_mcp.models import Record
from ep_mcp.models.archive import Cone, EquatorialPosition
from ep_mcp.models.ep_api import CandidateQuery, ManifestSource
from ep_mcp.models.ep_coverage import CoverageMode
from ep_mcp.models.ep_observations import ObservationMode

EPMode = Literal["fixture", "offline", "live"]
ArchiveMode = Literal["fixture", "offline", "live"]


class ConfigurationError(ValueError):
    """A startup error safe to write to stderr."""


class ConfigParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise ConfigurationError(
            "Invalid command line. Run ep-mcp --help for configuration options."
        )


class ServerConfig(Record):
    transport: Literal["stdio", "streamable-http"] = "stdio"
    tdic_session: bool = False
    http_port: Annotated[int, Field(ge=1024, le=65535)] = 8765
    http_bind_host: Literal["127.0.0.1", "0.0.0.0"] = "127.0.0.1"
    http_trusted_proxy_origins: tuple[str, ...] = ()
    http_allow_real_offline_export: bool = False
    http_public_archives: bool = False
    http_public_test: bool = False
    http_allow_live_ep: bool = False
    http_user_keys: Path | None = None
    http_self_service: bool = False
    http_oauth: bool = False
    http_audit_dir: Path | None = None
    http_allowed_network: tuple[str, ...] = ()
    ep_mode: EPMode = "offline"
    archive_mode: ArchiveMode = "live"
    nadc_first: bool = True
    archive_cache_seconds: Annotated[float, Field(ge=0, le=3600)] = 300
    offline_record_path: Path | None = None
    ep_coverage_mode: CoverageMode | None = None
    ep_coverage_export_path: Path | None = None
    ep_product_mode: ManifestSource | None = None
    ep_product_export_path: Path | None = None
    ep_observation_mode: ObservationMode | None = None
    ep_observation_export_path: Path | None = None
    ep_candidate_discovery_live: bool = False
    ep_alerts_live: bool = False
    ep_wxt_notices_path: Path | None = None
    atelparser_python: Path | None = None
    ep_query: CandidateQuery | None = None
    ep_timeout: Annotated[float, Field(gt=0, le=120)] = 25
    scientific_defaults: Path | None = None
    archive_timeout: Annotated[float, Field(gt=0, le=300)] = 60
    archive_concurrency: Annotated[int, Field(ge=1, le=32)] = 8
    archive_gaia_rows: Annotated[int, Field(ge=1, le=6000)] = 1000
    archive_ned_rows: Annotated[int, Field(ge=1, le=8000)] = 1000
    archive_simbad_rows: Annotated[int, Field(ge=1, le=500)] = 500
    archive_gcn_pages: Annotated[int, Field(ge=1, le=40)] = 8

    @field_validator("http_trusted_proxy_origins")
    @classmethod
    def validate_proxy_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        """Allow only exact HTTPS origins with DNS hostnames and optional ports."""
        normalized = []
        for origin in origins:
            parsed = urlsplit(origin)
            host = parsed.hostname or ""
            if (
                not re.fullmatch(r"[A-Za-z0-9.-]+", host)
                or any(not label or label.startswith("-") or label.endswith("-") for label in host.split("."))
                or parsed.scheme != "https"
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.netloc != host + (f":{parsed.port}" if parsed.port is not None else "")
                or parsed.port == 0
                or origin != f"https://{parsed.netloc}"
            ):
                raise ValueError("Trusted proxy must be an exact HTTPS origin")
            normalized.append(f"https://{host}" if parsed.port == 443 else origin)
        return tuple(dict.fromkeys(normalized))

    @property
    def coverage_mode(self) -> CoverageMode:
        return self.ep_coverage_mode or self.archive_mode

    @property
    def product_mode(self) -> ManifestSource:
        return self.ep_product_mode or self.archive_mode

    @property
    def observation_mode(self) -> ObservationMode:
        if self.personal_http and self.ep_mode == "offline" and self.ep_observation_mode is None:
            return self.archive_mode
        return self.ep_observation_mode or self.ep_mode

    @property
    def live_candidate_discovery(self) -> bool:
        return self.ep_candidate_discovery_live or self.ep_mode == "live"

    @property
    def personal_http(self) -> bool:
        return self.http_self_service or self.http_user_keys is not None

    @model_validator(mode="after")
    def compatible_modes(self) -> Self:
        if "fixture" in (self.ep_mode, self.archive_mode, self.observation_mode, self.coverage_mode, self.product_mode):
            raise ValueError("Synthetic modes are disabled.")
        if self.http_self_service and self.http_user_keys is not None:
            raise ValueError("Select self-service or the personal key list, not both.")
        if self.personal_http:
            if (not self.http_allow_live_ep or not self.http_trusted_proxy_origins
                    or any((self.offline_record_path, self.ep_coverage_export_path,
                            self.ep_product_export_path, self.ep_observation_export_path))):
                raise ValueError("User sessions require private live HTTP, HTTPS origins and no exports or fixtures.")
            if any(ip_network(net).prefixlen == 0 for net in self.http_allowed_network):
                raise ValueError("Specify restricted source networks.")
        elif self.http_public_test:
            if not self.http_allowed_network or any(ip_network(net).prefixlen == 0 for net in self.http_allowed_network):
                raise ValueError("Plain HTTP tests require restricted client networks.")
        elif self.http_allowed_network:
            raise ValueError("Source networks require personal HTTPS or public HTTP testing.")
        if self.http_public_test and (self.personal_http or not self.http_public_archives):
            raise ValueError("HTTP testing is restricted to public archives.")
        if self.tdic_session and self.transport != "stdio":
            raise ValueError("--tdic-session is only available for stdio.")
        profiles = (self.http_public_archives, self.http_allow_live_ep, self.http_allow_real_offline_export)
        if sum(profiles) > 1 or (any(profiles) and self.transport != "streamable-http"):
            raise ValueError("Select one HTTP access profile for Streamable HTTP.")
        if self.http_public_archives and (
            self.ep_mode != "offline"
            or self.live_candidate_discovery
            or any((self.offline_record_path, self.ep_coverage_export_path,
                    self.ep_product_export_path, self.ep_observation_export_path))
        ):
            raise ValueError("Public HTTP archives require offline EP without a candidate export and public archive sources.")
        if self.http_allow_live_ep and self.offline_record_path is not None:
            raise ValueError("Do not mix private live HTTP and a shared export.")
        if self.http_allow_real_offline_export and (
            self.transport != "streamable-http"
            or self.ep_mode != "offline"
            or self.observation_mode != "offline"
            or self.live_candidate_discovery
        ):
            raise ValueError("Real HTTP exports require offline EP, live or offline public archives, and offline EP observation access.")
        if self.transport == "streamable-http" and not any(profiles):
            raise ValueError("Choose a public, personal or owner-authorized HTTP profile.")
        if self.http_allow_real_offline_export and self.offline_record_path is None:
            raise ValueError("Real export mode requires --offline-record-path")
        if self.ep_mode == "live" and self.ep_query is None and not self.personal_http:
            raise ValueError("live EP mode requires an explicit candidate query")
        return self


def _candidate_query(args: argparse.Namespace) -> CandidateQuery:
    start = args.ep_start_time or os.getenv("EP_LIVE_START_TIME")
    end = args.ep_end_time or os.getenv("EP_LIVE_END_TIME")
    if not start or not end:
        raise ConfigurationError(
            "Live EP access requires --ep-start-time and --ep-end-time."
        )
    ra, dec, radius = args.ep_ra, args.ep_dec, args.ep_radius_deg
    if any(value is not None for value in (ra, dec, radius)) and None in (
        ra,
        dec,
        radius,
    ):
        raise ConfigurationError(
            "A TDIC cone requires --ep-ra, --ep-dec and --ep-radius-deg together."
        )
    try:
        cone = (
            Cone(
                center=EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="FK5_J2000"),
                radius=radius,
                unit="deg",
            )
            if ra is not None
            else None
        )
        return CandidateQuery(
            start=datetime.fromisoformat(start),
            end=datetime.fromisoformat(end),
            cone=cone,
        )
    except (ValueError, OverflowError) as exc:
        raise ConfigurationError(
            "Use an ordered EP window up to three days with timezone-aware ISO timestamps at whole seconds and a valid optional cone."
        ) from exc


def parse_config(argv: list[str] | None) -> ServerConfig:
    parser = ConfigParser(description="Run the read-only EP MCP server.")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--tdic-session", action="store_true",
                        help="Use the local stdio token saved by ep-mcp login. Clear with ep-mcp logout.")
    parser.add_argument("--http-port", type=int, default=8765, help="Loopback HTTP port")
    parser.add_argument("--http-bind-host", choices=("127.0.0.1", "0.0.0.0"),
                        help="HTTP listener address (use all interfaces inside a managed container)")
    parser.add_argument(
        "--http-trusted-proxy-origin", action="append",
        help="Exact HTTPS origin of a managed proxy (repeatable)",
    )
    parser.add_argument(
        "--http-allow-real-offline-export", action="store_true",
        help="Enable authorized real offline EP data behind an HTTP access token",
    )
    parser.add_argument("--http-public-test", action="store_true",
                        help="Temporary HTTP testing with public archives and restricted client networks only")
    parser.add_argument("--http-public-archives", action="store_true",
                        help="Enable credential-free public archive HTTP service without a candidate export")
    parser.add_argument("--http-allow-live-ep", action="store_true",
                        help="Enable owner-authorized live EP over private token-protected HTTP")
    parser.add_argument("--http-user-keys", type=Path, help="Personal MCP key SHA-256 digest file for native HTTPS")
    parser.add_argument("--http-self-service", action="store_true",
                        help="Enable browser-based TDIC authorization over native HTTPS")
    parser.add_argument("--http-allowed-network", action="append", help="Direct peer IP or CIDR (repeatable, optional for personal HTTPS, required for HTTP tests)")
    parser.add_argument("--ep-mode", choices=("offline", "live"))
    parser.add_argument("--archive-mode", choices=("offline", "live"))
    parser.add_argument("--offline-record-path", type=Path)
    parser.add_argument(
        "--ep-coverage-mode", choices=("offline", "live"),
        help="Public coverage source (defaults to archive mode, independent of candidate access)",
    )
    parser.add_argument("--ep-coverage-export-path", type=Path)
    parser.add_argument(
        "--ep-product-mode", choices=("offline", "live"),
        help="Public product manifest source (defaults to archive mode)",
    )
    parser.add_argument("--ep-product-export-path", type=Path)
    parser.add_argument(
        "--ep-observation-mode", choices=("offline", "live"),
        help="FXT search and WXT version navigation source (defaults to EP mode)",
    )
    parser.add_argument("--ep-observation-export-path", type=Path)
    parser.add_argument(
        "--ep-alerts-live", action="store_true",
        help="Enable public GCN and ATel queries independently of archive mode",
    )
    parser.add_argument(
        "--ep-wxt-notices-path", type=Path,
        help="Server-local JSONL capture of public GCN EP/WXT Notices",
    )
    parser.add_argument(
        "--atelparser-python", type=Path,
        help="Python interpreter with atelParser 1.0.2 for ATel publication details",
    )
    parser.add_argument(
        "--ep-candidate-discovery-live", action="store_true",
        help="Allow authorized per-call WXT discovery without a startup candidate snapshot",
    )
    parser.add_argument(
        "--ep-start-time", help="Live candidate window start (ISO 8601 with timezone)"
    )
    parser.add_argument(
        "--ep-end-time", help="Live candidate window end (ISO 8601 with timezone)"
    )
    parser.add_argument(
        "--ep-ra", type=float, help="Optional live cone RA (FK5 J2000 degrees)"
    )
    parser.add_argument(
        "--ep-dec", type=float, help="Optional live cone Dec (FK5 J2000 degrees)"
    )
    parser.add_argument("--ep-radius-deg", type=float)
    parser.add_argument("--ep-timeout", type=float, metavar="SECONDS")
    parser.add_argument("--scientific-defaults", type=Path)
    parser.add_argument("--archive-timeout", type=float, metavar="SECONDS")
    parser.add_argument("--archive-concurrency", type=int)
    parser.add_argument("--archive-gaia-rows", type=int)
    parser.add_argument("--archive-ned-rows", type=int)
    parser.add_argument("--archive-simbad-rows", type=int)
    parser.add_argument("--archive-gcn-pages", type=int)
    args = parser.parse_args(argv)
    networks = os.getenv("EP_HTTP_ALLOWED_NETWORKS", "")
    ep_mode = args.ep_mode or os.getenv("EP_PROVIDER_MODE", "offline")
    archive_mode = args.archive_mode or os.getenv(
        "EP_ARCHIVE_MODE", "live" if args.transport == "streamable-http" else "offline"
    )
    window = args.ep_start_time or args.ep_end_time or os.getenv("EP_LIVE_START_TIME") or os.getenv("EP_LIVE_END_TIME")
    ep_query = _candidate_query(args) if ep_mode == "live" or window else None
    try:
        return ServerConfig.model_validate(
            {
                "transport": args.transport,
                "tdic_session": args.tdic_session,
                "http_port": args.http_port,
                "http_bind_host": args.http_bind_host or os.getenv("EP_HTTP_BIND_HOST", "127.0.0.1"),
                "http_allow_real_offline_export": args.http_allow_real_offline_export,
                "http_public_archives": args.http_public_archives,
                "http_public_test": args.http_public_test,
                "http_allow_live_ep": args.http_allow_live_ep,
                "http_user_keys": args.http_user_keys,
                "http_self_service": args.http_self_service,
                "http_oauth": os.getenv("EP_HTTP_OAUTH", "false"),
                "http_audit_dir": os.getenv("EP_HTTP_AUDIT_DIR") or None,
                "http_allowed_network": args.http_allowed_network or (
                    tuple(v.strip() for v in networks.split(",")) if networks else ()
                ),
                "http_trusted_proxy_origins": args.http_trusted_proxy_origin
                if args.http_trusted_proxy_origin is not None
                else tuple(filter(None, (value.strip() for value in os.getenv("EP_HTTP_TRUSTED_PROXY_ORIGINS", "").split(",")))),
                "ep_mode": ep_mode,
                "archive_mode": archive_mode,
                "nadc_first": os.getenv("EP_NADC_FIRST", "true"),
                "archive_cache_seconds": os.getenv("EP_ARCHIVE_CACHE_SECONDS", "300"),
                "ep_query": ep_query,
                "ep_timeout": args.ep_timeout
                if args.ep_timeout is not None
                else os.getenv("EP_LIVE_TIMEOUT", "25"),
                "offline_record_path": args.offline_record_path
                or os.getenv("EP_OFFLINE_RECORD_PATH")
                or None,
                "ep_coverage_mode": args.ep_coverage_mode
                or os.getenv("EP_COVERAGE_MODE") or None,
                "ep_coverage_export_path": args.ep_coverage_export_path
                or os.getenv("EP_COVERAGE_EXPORT_PATH") or None,
                "ep_product_mode": args.ep_product_mode
                or os.getenv("EP_PRODUCT_MODE") or None,
                "ep_product_export_path": args.ep_product_export_path
                or os.getenv("EP_PRODUCT_EXPORT_PATH") or None,
                "ep_observation_mode": args.ep_observation_mode
                or os.getenv("EP_OBSERVATION_MODE") or ("live" if args.http_public_archives and archive_mode == "live" else None),
                "ep_observation_export_path": args.ep_observation_export_path
                or os.getenv("EP_OBSERVATION_EXPORT_PATH") or None,
                "ep_candidate_discovery_live": args.ep_candidate_discovery_live,
                "ep_alerts_live": args.ep_alerts_live,
                "ep_wxt_notices_path": args.ep_wxt_notices_path or os.getenv("EP_WXT_NOTICES_PATH"),
                "atelparser_python": args.atelparser_python
                or os.getenv("EP_ATELPARSER_PYTHON") or None,
                "scientific_defaults": args.scientific_defaults,
                "archive_timeout": args.archive_timeout
                if args.archive_timeout is not None
                else os.getenv("EP_ARCHIVE_TIMEOUT", "60"),
                "archive_concurrency": args.archive_concurrency
                if args.archive_concurrency is not None
                else os.getenv("EP_ARCHIVE_CONCURRENCY", "8"),
                "archive_gaia_rows": args.archive_gaia_rows if args.archive_gaia_rows is not None else 1000,
                "archive_ned_rows": args.archive_ned_rows if args.archive_ned_rows is not None else 1000,
                "archive_simbad_rows": args.archive_simbad_rows if args.archive_simbad_rows is not None else 500,
                "archive_gcn_pages": args.archive_gcn_pages if args.archive_gcn_pages is not None else 8,
            }
        )
    except ValidationError as exc:
        if args.transport == "streamable-http":
            raise ConfigurationError(
                "Check HTTP provider modes, real offline export opt-in, unprivileged port and exact HTTPS trusted proxy origins."
            ) from exc
        raise ConfigurationError(
            "Check EP and archive modes, timeouts, and archive request budgets."
        ) from exc
