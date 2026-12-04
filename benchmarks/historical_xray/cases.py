"""Scope and position inputs for the historical X-ray pilot."""

from pathlib import Path

import yaml  # type: ignore[import-untyped]

from ep_mcp.models import Record
from ep_mcp.models.archive import EquatorialPosition

DIRECTORY = Path(__file__).resolve().parent
ROOT = DIRECTORY.parents[1]


class Case(Record):
    id: str
    position: EquatorialPosition
    scope: str
    operations: list[str]
    sources: list[str]


class LiteratureReplay(Record):
    id: str
    reference: str
    source: str
    scope: str


class Manifest(Record):
    dataset_id: str
    version: str
    review_status: str
    cases: list[Case]
    literature_replays: list[LiteratureReplay]


def load_manifest() -> Manifest:
    return Manifest.model_validate(
        yaml.safe_load((DIRECTORY / "manifest.yaml").read_text())
    )
