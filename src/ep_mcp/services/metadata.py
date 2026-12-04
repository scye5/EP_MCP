"""Resolve versioned project policy with attributed measurement metadata."""

import math
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Annotated, Literal

import yaml  # type: ignore[import-untyped]
import astropy.units as u  # type: ignore[import-untyped]
from astropy.time import Time  # type: ignore[import-untyped]
from pydantic import Field, JsonValue, field_validator

from ep_mcp.models import Epoch, Probability, Record, Text
from ep_mcp.models.observation import ScientificParameter, SourceContext

WXT_METADATA = (
    "native_pos_err_unit",
    "pos_err_containment_probability",
    "flux_energy_band_kev",
)
DECLARED_METADATA = (
    "coordinate_reference",
    "coordinate_epoch",
    "flux_unit",
    "exposure_unit",
    "observation_time_scale",
    "pos_err_confidence_definition",
)
EXPOSURE_UNIT = "s"
ARCSEC_PER_UNIT = {"arcsec": 1, "arcmin": 60, "deg": 3600}
NUMERIC_EPOCH_FORMATS = frozenset({"jyear", "byear", "jd", "mjd"})
TEXT_EPOCH_FORMATS = frozenset({"jyear_str", "byear_str", "iso", "isot"})


class MeasurementMetadata(Record):
    """Attributed attributes for one measurement or a dataset that shares them."""

    evidence: Text
    flux_statistic: Literal["peak", "mean"] | None = None
    flux_absorption: Literal["absorbed", "unabsorbed"] | None = None
    physical_duration: Annotated[float, Field(ge=0, strict=True)] | None = Field(
        default=None,
        description="Explicitly attributed physical transient duration in seconds.",
    )
    native_pos_err_unit: Literal["arcsec", "arcmin", "deg"] | None = None
    pos_err_containment_probability: (
        Annotated[Probability, Field(strict=True)] | None
    ) = None
    pos_err_confidence_definition: Text | None = None
    coordinate_reference: Text | None = None
    coordinate_epoch: Epoch | None = None
    flux_unit: Text | None = None
    exposure_unit: Text | None = None
    observation_time_scale: Text | None = None
    flux_energy_band_kev: (
        tuple[
            Annotated[float, Field(gt=0, strict=True)],
            Annotated[float, Field(gt=0, strict=True)],
        ]
        | None
    ) = None

    @field_validator("evidence")
    @classmethod
    def attributed(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("metadata requires attributed evidence")
        return value

    @field_validator("flux_energy_band_kev")
    @classmethod
    def ordered_band(
        cls, band: tuple[float, float] | None
    ) -> tuple[float, float] | None:
        if band is not None and band[0] >= band[1]:
            raise ValueError("energy bounds must increase")
        return band


def _valid_epoch(epoch: Epoch | None) -> bool:
    if epoch is None:
        return False
    try:
        value: str | float = epoch.value
        if epoch.format in NUMERIC_EPOCH_FORMATS:
            value = float(epoch.value)
            if not math.isfinite(value):
                return False
        elif epoch.format not in TEXT_EPOCH_FORMATS:
            return False
        Time(
            value,
            format=epoch.format,
            scale=epoch.scale.lower() if epoch.scale else None,
        )
    except (ValueError, TypeError, OverflowError):
        return False
    return True


def _matches_unit(value: str, expected: str) -> bool:
    if expected == EXPOSURE_UNIT and value in {"sec", "second", "seconds"}:
        return True
    try:
        return bool(u.Unit(value, parse_strict="silent") == u.Unit(expected))
    except ValueError:
        return False


def _check_declared_metadata(
    params: dict[str, ScientificParameter[JsonValue]],
    measurement: MeasurementMetadata,
    declared: dict[str, JsonValue],
    issues: dict[str, str],
) -> None:
    for key in DECLARED_METADATA:
        value = declared.get(key)
        if value is None:
            continue
        expected = params[key].value if key in params else None
        if key == "coordinate_epoch":
            valid = _valid_epoch(measurement.coordinate_epoch)
        else:
            assert isinstance(value, str)
            if key == "exposure_unit":
                expected = EXPOSURE_UNIT
            if key in ("flux_unit", "exposure_unit") and isinstance(expected, str):
                valid = _matches_unit(value.strip(), expected)
            elif isinstance(expected, str):
                valid = value.strip().casefold() == expected.casefold()
            else:
                valid = bool(value.strip())
        if not valid:
            issues[f"metadata.{key}"] = (
                f"declared metadata conflicts with {expected}"
                if expected is not None
                else "invalid declared metadata"
            )
        params[key] = ScientificParameter(
            value=(expected if expected is not None else value) if valid else None,
            status="confirmed" if valid else "unknown",
            evidence=measurement.evidence,
        )


class MetadataResolver:
    """Load the caller-selected YAML policy and apply defaults per attribute."""

    def __init__(self, path: Path | Traversable):
        policy = yaml.safe_load(path.read_text())
        self.version = str(policy["version"])
        self.source = f"{path.name} v{self.version} ({policy['source']})"
        mentor_confirmation = policy.get("mentor_confirmation")
        self.mentor_source = (
            f"{mentor_confirmation} ({path.name} v{self.version})"
            if mentor_confirmation
            else self.source
        )
        self.confirmed = policy["confirmed"]
        self.confirmed_wxt = policy.get("confirmed_wxt", {})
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
        declared = measurement.model_dump(mode="json") if measurement else {}
        for key, value in self.confirmed.items():
            params[key] = ScientificParameter(
                value=value,
                status="confirmed",
                evidence=self.mentor_source
                if key == "candidate_id_persistence"
                else self.source,
            )
        for key in self.unknown:
            value = (
                declared.get(key)
                if key in ("flux_statistic", "flux_absorption", "physical_duration")
                else None
            )
            params[key] = ScientificParameter(
                value=value,
                status="confirmed" if value is not None else "unknown",
                evidence=measurement.evidence
                if value is not None and measurement
                else self.source,
            )
        wxt = self.wxt.model_dump(mode="json")
        for key in WXT_METADATA:
            default = wxt[key]
            value = declared.get(key)
            confirmed = key in self.confirmed_wxt
            if confirmed:
                default = self.confirmed_wxt[key]
            display_unit = (
                key == "native_pos_err_unit"
                and context.serializer == "NotebookQuickToolSO"
            )
            default_applies = (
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
                if default_applies and value != default:
                    issues["metadata." + key] = (
                        f"verified measurement {value!r} overrides "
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
            elif default_applies:
                param = ScientificParameter(
                    value=default,
                    status="confirmed" if confirmed else "inferred",
                    evidence=self.mentor_source if confirmed else self.source,
                    assumptions=() if confirmed else (key,),
                )
            else:
                param = ScientificParameter(
                    value=None, status="unknown", evidence=self.source
                )
            params[key] = param
        if instrument == "WXT" and "adopted_radius_arcsec" in self.confirmed_wxt:
            params["adopted_radius_arcsec"] = ScientificParameter(
                value=self.confirmed_wxt["adopted_radius_arcsec"],
                status="confirmed",
                evidence=self.mentor_source,
            )
        if measurement is not None:
            _check_declared_metadata(params, measurement, declared, issues)
        return params
