"""Read processed detections from a local snapshot with explicit release context."""

from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path
from typing import Protocol

from ep_mcp.models import Record
from ep_mcp.models.observation import Observation, SourceContext, SourceObservation
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize


class EPProvider(Protocol):
    def list_candidates(self) -> Iterator[Observation]: ...

    def get_candidate(self, detection_id: str) -> Observation | None: ...


class Export(Record):
    context: SourceContext
    records: list[SourceObservation]
    measurement_metadata: MeasurementMetadata | None = None


class AmbiguousCandidateID(ValueError):
    """More than one row in the current snapshot has this candidate identifier."""


class InvalidCandidateID(ValueError):
    """An identifier is outside the provider's documented namespace."""


def candidate_by_id(
    rows: Iterator[Observation], detection_id: str
) -> Observation | None:
    """Match the canonical EP id within the selected snapshot."""
    matches = (row for row in rows if row.identity.id == detection_id)
    first = next(matches, None)
    if next(matches, None) is not None:
        raise AmbiguousCandidateID("ambiguous detection ID in this snapshot")
    return first


class OfflineEPProvider:
    """Serve one JSON export. Ambiguous detection IDs require a narrower snapshot."""

    def __init__(self, path: Path, resolver: MetadataResolver):
        self._load(path.read_text(encoding="utf-8-sig"), resolver)

    def _load(self, data: str, resolver: MetadataResolver) -> None:
        self._export = Export.model_validate_json(data)
        self._resolver = resolver

    def list_candidates(self) -> Iterator[Observation]:
        for row in self._export.records:
            yield normalize(
                row,
                self._export.context,
                self._resolver,
                self._export.measurement_metadata,
            )

    @property
    def context(self) -> SourceContext:
        return self._export.context

    def get_candidate(self, detection_id: str) -> Observation | None:
        return candidate_by_id(self.list_candidates(), detection_id)


class FixtureEPProvider(OfflineEPProvider):
    """Serve only the bundled, explicitly synthetic test inventory."""

    def __init__(self, resolver: MetadataResolver):
        resource = files("ep_mcp.adapters").joinpath("data/synthetic_export.json")
        self._load(resource.read_text(), resolver)
        if not self._export.context.synthetic:
            raise ValueError("fixture lacks synthetic designation")


class EmptyEPProvider:
    """Credential-free mode with no supplied local candidate snapshot."""

    def list_candidates(self) -> Iterator[Observation]:
        return iter(())

    def get_candidate(self, detection_id: str) -> Observation | None:
        return None
