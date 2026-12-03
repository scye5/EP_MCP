"""Process configuration. Archive access and candidate access are independent."""

import argparse
import os
from pathlib import Path
from typing import Annotated, Literal, Never, Self

from pydantic import Field, ValidationError, model_validator

from ep_mcp.models import Record

EPMode = Literal["fixture", "offline"]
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
    scientific_defaults: Path | None = None
    archive_timeout: Annotated[float, Field(gt=0, le=120)] = 30
    archive_concurrency: Annotated[int, Field(ge=1, le=32)] = 8

    @model_validator(mode="after")
    def compatible_modes(self) -> Self:
        if self.ep_mode == "offline" and self.offline_record_path is None:
            raise ValueError("offline EP mode requires --offline-record-path")
        if self.ep_mode == "fixture" and self.archive_mode == "live":
            raise ValueError("live archive mode requires an offline EP export")
        return self


def parse_config(argv: list[str] | None) -> ServerConfig:
    parser = ConfigParser(description="Run the read-only EP MCP server over stdio.")
    parser.add_argument("--ep-mode", choices=("fixture", "offline", "live"))
    parser.add_argument("--archive-mode", choices=("fixture", "offline", "live"))
    parser.add_argument("--offline-record-path", type=Path)
    parser.add_argument("--scientific-defaults", type=Path)
    parser.add_argument("--archive-timeout", type=float, metavar="SECONDS")
    parser.add_argument("--archive-concurrency", type=int)
    args = parser.parse_args(argv)
    ep_mode = args.ep_mode or os.getenv("EP_PROVIDER_MODE", "fixture")
    if ep_mode == "live":
        raise ConfigurationError(
            "Live EP access is unavailable in M5.1. Select fixture or offline mode."
        )
    archive_mode = args.archive_mode or os.getenv("EP_ARCHIVE_MODE", ep_mode)
    try:
        return ServerConfig.model_validate(
            {
                "ep_mode": ep_mode,
                "archive_mode": archive_mode,
                "offline_record_path": args.offline_record_path
                or os.getenv("EP_OFFLINE_RECORD_PATH")
                or None,
                "scientific_defaults": args.scientific_defaults,
                "archive_timeout": args.archive_timeout
                if args.archive_timeout is not None
                else os.getenv("EP_ARCHIVE_TIMEOUT", "30"),
                "archive_concurrency": args.archive_concurrency
                if args.archive_concurrency is not None
                else os.getenv("EP_ARCHIVE_CONCURRENCY", "8"),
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
                "Live archive mode requires an offline EP export."
            ) from exc
        raise ConfigurationError(
            "Check EP and archive modes, timeout (0–120 s), and concurrency (1–32)."
        ) from exc
