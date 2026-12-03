"""Resolve versioned project policy with attributed measurement metadata."""

from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Annotated, Literal

import yaml  # type: ignore[import-untyped]
from pydantic import Field, JsonValue, model_validator
from typing import Self

from ep_mcp.models import Probability, Record, Text
from ep_mcp.models.observation import ScientificParameter, SourceContext


class MeasurementMetadata(Record):
    """Verified attributes applying to the values in this particular representation."""

    evidence: Text
    flux_statistic: Literal["peak", "mean"] | None = None
    flux_absorption: Literal["absorbed", "unabsorbed"] | None = None
    native_pos_err_unit: Literal["arcsec", "arcmin", "deg"] | None = None
    pos_err_containment_probability: Probability | None = None
    flux_energy_band_kev: (
        tuple[Annotated[float, Field(gt=0)], Annotated[float, Field(gt=0)]] | None
    ) = None

    @model_validator(mode="after")
    def ordered_band(self) -> Self:
        if (
            self.flux_energy_band_kev
            and self.flux_energy_band_kev[0] >= self.flux_energy_band_kev[1]
        ):
            raise ValueError("energy bounds must increase")
        return self


class MetadataResolver:
    """Load the caller-selected YAML policy and apply defaults per attribute."""

    def __init__(self, path: Path | Traversable):
        policy = yaml.safe_load(path.read_text())
        self.version = str(policy["version"])
        self.source = f"{path.name} v{self.version} ({policy['source']})"
        self.confirmed = policy["confirmed"]
        self.unknown = policy["unknown"]
        self.wxt = MeasurementMetadata(
            evidence=self.source, **policy["inferred"]["WXT"]
        )

    def resolve(
        self,
        context: SourceContext,
        instrument: str | None,
        measurement: MeasurementMetadata | None,
        issues: dict[str, str],
    ) -> dict[str, ScientificParameter[JsonValue]]:
        params: dict[str, ScientificParameter[JsonValue]] = {}
        for key, value in self.confirmed.items():
            params[key] = ScientificParameter(
                value=value, status="confirmed", evidence=self.source
            )
        for key in self.unknown:
            value = (
                getattr(measurement, key, None)
                if key in ("flux_statistic", "flux_absorption")
                else None
            )
            params[key] = ScientificParameter(
                value=value,
                status="confirmed" if value is not None else "unknown",
                evidence=measurement.evidence
                if value is not None and measurement
                else self.source,
            )
        for key, default in self.wxt.model_dump(
            mode="json", exclude={"evidence", "flux_absorption", "flux_statistic"}
        ).items():
            value = (
                measurement.model_dump(mode="json").get(key) if measurement else None
            )
            display_unit = (
                key == "native_pos_err_unit"
                and context.serializer == "NotebookQuickToolSO"
            )
            inferred_applies = (
                instrument == "WXT"
                and default is not None
                and (key != "native_pos_err_unit" or context.serializer == "native")
            )
            if display_unit and value not in (None, "arcsec"):
                issues["metadata." + key] = (
                    "measurement conflicts with serializer arcseconds"
                )
                param = ScientificParameter[JsonValue](
                    value=None,
                    status="unknown",
                    evidence=measurement.evidence if measurement else self.source,
                )
            elif measurement and value is not None:
                if inferred_applies and value != default:
                    issues["metadata." + key] = (
                        f"verified measurement {value!r} overrides inferred "
                        f"WXT default {default!r} ({self.source})"
                    )
                param = ScientificParameter(
                    value=value, status="confirmed", evidence=measurement.evidence
                )
            elif display_unit:
                param = ScientificParameter(
                    value="arcsec",
                    status="confirmed",
                    evidence="TDIC 0.1.0 NotebookQuickToolSO.pos_err",
                )
            elif inferred_applies:
                param = ScientificParameter(
                    value=default,
                    status="inferred",
                    evidence=self.source,
                    assumptions=(key,),
                )
            else:
                param = ScientificParameter(
                    value=None, status="unknown", evidence=self.source
                )
            params[key] = param
        return params
