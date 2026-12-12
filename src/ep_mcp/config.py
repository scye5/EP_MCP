"""Process configuration. Archive access and candidate access are independent."""

import argparse
import os
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Never, Self

from pydantic import Field, ValidationError, model_validator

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
    ep_mode: EPMode = "fixture"
    archive_mode: ArchiveMode = "fixture"
    offline_record_path: Path | None = None
    ep_coverage_mode: CoverageMode | None = None
    ep_coverage_export_path: Path | None = None
    ep_product_mode: ManifestSource | None = None
    ep_product_export_path: Path | None = None
    ep_observation_mode: ObservationMode | None = None
    ep_observation_export_path: Path | None = None
    ep_candidate_discovery_live: bool = False
    ep_alerts_live: bool = False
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

    @property
    def coverage_mode(self) -> CoverageMode:
        return self.ep_coverage_mode or self.archive_mode

    @property
    def product_mode(self) -> ManifestSource:
        return self.ep_product_mode or self.archive_mode

    @property
    def observation_mode(self) -> ObservationMode:
        return self.ep_observation_mode or self.ep_mode

    @property
    def live_candidate_discovery(self) -> bool:
        return self.ep_candidate_discovery_live or self.ep_mode == "live"

    @model_validator(mode="after")
    def compatible_modes(self) -> Self:
        if self.ep_mode == "offline" and self.offline_record_path is None:
            raise ValueError("offline EP mode requires --offline-record-path")
        if self.ep_mode == "live" and self.ep_query is None:
            raise ValueError("live EP mode requires an explicit candidate query")
        if self.ep_mode == "fixture" and self.archive_mode == "live":
            raise ValueError(
                "live archive mode requires an offline EP export or live EP snapshot"
            )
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
    parser = ConfigParser(description="Run the read-only EP MCP server over stdio.")
    parser.add_argument("--ep-mode", choices=("fixture", "offline", "live"))
    parser.add_argument("--archive-mode", choices=("fixture", "offline", "live"))
    parser.add_argument("--offline-record-path", type=Path)
    parser.add_argument(
        "--ep-coverage-mode", choices=("fixture", "offline", "live"),
        help="Public coverage source (defaults to archive mode, independent of candidate access)",
    )
    parser.add_argument("--ep-coverage-export-path", type=Path)
    parser.add_argument(
        "--ep-product-mode", choices=("fixture", "offline", "live"),
        help="Public product manifest source (defaults to archive mode)",
    )
    parser.add_argument("--ep-product-export-path", type=Path)
    parser.add_argument(
        "--ep-observation-mode", choices=("fixture", "offline", "live"),
        help="FXT search and WXT version navigation source (defaults to EP mode)",
    )
    parser.add_argument("--ep-observation-export-path", type=Path)
    parser.add_argument(
        "--ep-alerts-live", action="store_true",
        help="Enable public GCN and ATel queries independently of archive mode",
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
    ep_mode = args.ep_mode or os.getenv("EP_PROVIDER_MODE", "fixture")
    archive_mode = args.archive_mode or os.getenv(
        "EP_ARCHIVE_MODE", "fixture" if ep_mode == "fixture" else "offline"
    )
    ep_query = _candidate_query(args) if ep_mode == "live" else None
    try:
        return ServerConfig.model_validate(
            {
                "ep_mode": ep_mode,
                "archive_mode": archive_mode,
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
                or os.getenv("EP_OBSERVATION_MODE") or None,
                "ep_observation_export_path": args.ep_observation_export_path
                or os.getenv("EP_OBSERVATION_EXPORT_PATH") or None,
                "ep_candidate_discovery_live": args.ep_candidate_discovery_live,
                "ep_alerts_live": args.ep_alerts_live,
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
        if ep_mode == "offline" and not (
            args.offline_record_path or os.getenv("EP_OFFLINE_RECORD_PATH")
        ):
            raise ConfigurationError(
                "Offline EP mode requires --offline-record-path or EP_OFFLINE_RECORD_PATH."
            ) from exc
        if ep_mode == "fixture" and archive_mode == "live":
            raise ConfigurationError(
                "Live archive mode requires an offline EP export or live EP snapshot."
            ) from exc
        raise ConfigurationError(
            "Check EP and archive modes, timeouts, and archive request budgets."
        ) from exc
