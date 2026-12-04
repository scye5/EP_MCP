"""Independent reference labels and frozen measurements for M6.4."""

from pathlib import Path
from typing import Literal, Self

import yaml  # type: ignore[import-untyped]
from pydantic import Field, model_validator

from ep_mcp.models import EnergyBand, Epoch, Positive, Record
from ep_mcp.models.observation import Nonnegative

DIRECTORY = Path(__file__).resolve().parent
MANIFEST = DIRECTORY / "manifest.yaml"
CATALOGUES = DIRECTORY / "catalogue-snapshot.json"

Outcome = Literal[
    "stellar_flare_candidate",
    "known_stellar_xray_source",
    "agn_candidate",
    "known_agn_with_enhanced_xray_activity",
    "other_astrophysical_source",
    "unresolved",
]


class Flux(Record):
    value: Positive
    band: tuple[Positive, Positive]
    errors: tuple[Nonnegative, Nonnegative] | None = None
    statistic: Literal["peak", "mean"]
    source: str
    locator: str
    convention: str
    observation_id: str | None = None
    band_interpreted: bool = False

    @property
    def energy_band(self) -> EnergyBand:
        return EnergyBand(low_kev=self.band[0], high_kev=self.band[1])


class Case(Record):
    id: str
    category: str
    references: list[str] = Field(min_length=1)
    identity: list[str]
    outcome: Outcome
    rationale: str
    temporal_reference: str | None = None
    flare: bool | None = None
    agn_host: bool | None = None
    enhanced: bool | None = None
    named: str | None = None
    cone: str | None = None
    reported_alternatives: list[str] = Field(default_factory=list)
    distance_snapshot: Literal["gaia-proxima.tsv", "gaia-trappist.tsv"] | None = None
    flux: Flux | None = None
    published_distance_pc: Positive | None = None
    published_luminosity_erg_s: Positive | None = None
    bolometric_solar: tuple[Positive, Positive] | None = None
    bolometric_source: str | None = None
    comparison_flux: Positive | None = None
    comparison_description: str | None = None
    comparison_epoch: Epoch | None = None
    comparison_errors: tuple[Nonnegative, Nonnegative] | None = None
    comparison_observation_id: str | None = None

    @model_validator(mode="after")
    def check_provenance(self) -> Self:
        if (
            sum(
                bool(item)
                for item in (self.named, self.cone, self.reported_alternatives)
            )
            != 1
        ):
            raise ValueError("declare one input association path")
        if self.enhanced is not None and self.agn_host is not True:
            raise ValueError(
                "enhancement labels require an independently established AGN"
            )
        if any(not url.startswith("https://") for url in self.references):
            raise ValueError("reference labels require public source URLs")
        if self.bolometric_solar and (
            not (self.bolometric_source and self.published_distance_pc and self.flux)
            or self.bolometric_solar[1] >= self.bolometric_solar[0]
        ):
            raise ValueError(
                "bolometric reconstruction requires source, distance and valid fluxes"
            )
        if self.comparison_flux and not (self.flux and self.comparison_description):
            raise ValueError("flux comparison requires measurement definition")
        if (
            self.comparison_epoch
            or self.comparison_errors
            or self.comparison_observation_id
        ) and not self.comparison_flux:
            raise ValueError("comparison metadata requires a comparison flux")
        return self


class Manifest(Record):
    dataset_id: Literal["ep-m64-physical-hypotheses"]
    version: Literal["1"]
    cases: list[Case]

    @model_validator(mode="after")
    def unique_cases(self) -> Self:
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("duplicate case identifier")
        return self


def load_manifest() -> Manifest:
    return Manifest.model_validate(yaml.safe_load(MANIFEST.read_text()))
