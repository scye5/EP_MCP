"""Inputs and independently sourced labels for the counterpart benchmark."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml  # type: ignore[import-untyped]
from pydantic import Field, model_validator

from ep_mcp.models import Probability, Record
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.observation import (
    Observation,
    ScientificParameter,
    SourceContext,
    SourceObservation,
)
from ep_mcp.services.association import SearchPolicy
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = Path(__file__).resolve().parent
POLICY = ROOT / "config/scientific_defaults.yaml"
STAMP = datetime(2026, 12, 3, tzinfo=UTC)


class Reference(Record):
    id: str
    status: Literal["confirmed", "plausible", "rejected", "unresolved"]
    aliases: list[str]
    sources: list[str] = Field(default_factory=list)
    rationale: str


class Case(Record):
    id: str
    origin: Literal["observed", "synthetic"]
    scope: Literal["wxt_event", "fxt_event", "catalogue_probe", "control"]
    stratum: Literal["isolated", "crowded", "ambiguous", "incomplete", "unresolved"]
    state: Literal["resolved", "ambiguous", "negative", "unresolved"]
    position: EquatorialPosition | None = None
    epoch_utc: str | None = None
    reported_arcmin: float | None = None
    published_confidence: Probability | None = None
    input_source: str | None = None
    scenario: Literal["crowd", "tie", "empty", "interloper", "provider_loss"] | None = (
        None
    )
    references: list[Reference]

    @model_validator(mode="after")
    def check_case(self) -> Self:
        if len({ref.id for ref in self.references}) != len(self.references):
            raise ValueError("duplicate reference ID in a case")
        if self.origin == "observed":
            if (
                self.position is None
                or not self.input_source
                or self.scenario is not None
            ):
                raise ValueError(
                    "observed cases require published positions and provenance"
                )
            if not all(ref.sources for ref in self.references):
                raise ValueError(
                    "observed reference labels require independent sources"
                )
        elif self.scenario is None or self.scope != "control":
            raise ValueError("synthetic cases require a construction recipe")
        if (
            self.state == "resolved"
            and sum(r.status == "confirmed" for r in self.references) != 1
        ):
            raise ValueError("resolved cases require exactly one confirmed reference")
        return self


class Manifest(Record):
    dataset_id: str
    version: str
    review_status: str
    providers: tuple[Literal["SIMBAD"], Literal["NED"], Literal["Gaia"]]
    row_budget: Annotated[int, Field(gt=0, le=100)]
    top_k: list[Annotated[int, Field(gt=0)]]
    cases: list[Case]

    @model_validator(mode="after")
    def check_case_ids(self) -> Self:
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("duplicate case ID in the manifest")
        return self


def load_manifest() -> Manifest:
    return Manifest.model_validate(
        yaml.safe_load((DIRECTORY / "manifest.yaml").read_text())
    )


def observation(
    case: Case, policy: MetadataResolver
) -> tuple[Observation, SearchPolicy]:
    pos = case.position or EquatorialPosition(ra_deg=0, dec_deg=0, frame="ICRS")
    wxt = case.scope in {"wxt_event", "control"}
    probe = case.scope == "catalogue_probe"
    evidence = case.input_source or f"Synthetic recipe {case.scenario}"
    raw = SourceObservation(
        id=case.id,
        ra=pos.ra_deg,
        dec=pos.dec_deg,
        pos_err=3.5 if probe or case.scenario else case.reported_arcmin,
        obs_time=case.epoch_utc,
    )
    context = SourceContext(
        origin=evidence,
        release="m62-benchmark-v0.1.0",
        serializer="native",
        instrument="WXT" if wxt else ("FXT" if case.scope == "fxt_event" else None),
        synthetic=case.origin == "synthetic",
        retrieved_at=STAMP,
    )
    measurement = None
    if case.scope == "fxt_event":
        measurement = MeasurementMetadata(
            evidence=evidence,
            native_pos_err_unit="arcmin",
            pos_err_containment_probability=case.published_confidence,
        )
    elif probe:
        measurement = MeasurementMetadata(
            evidence="Benchmark-only 210 arcsec search geometry at a published position",
            native_pos_err_unit="arcmin",
        )
    row = normalize(raw, context, policy, measurement)
    row.metadata["coordinate_reference"] = ScientificParameter(
        value=pos.frame, status="confirmed", evidence=evidence
    )
    if probe:
        row.metadata["pos_err_containment_probability"] = ScientificParameter(
            value=0.9,
            status="inferred",
            evidence="Benchmark-only conditional scoring model",
            assumptions=("illustrative Gaussian containment for catalogue probe",),
        )
    search = SearchPolicy(
        frame=pos.frame,
        rationale="M6.2 benchmark. Native-epoch search with no additional padding.",
    )
    return row, search
