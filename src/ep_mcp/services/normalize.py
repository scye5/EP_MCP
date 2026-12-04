"""Project a processed detection while retaining every native field and invalid value."""

import ast
import hashlib
import json
import math
from datetime import UTC, datetime

from typing import TypeVar

from pydantic import ValidationError

from ep_mcp.models import Record
from ep_mcp.models.observation import (
    Activity,
    Classification,
    DetectionLocalization,
    DetectionQuality,
    Identity,
    Nonnegative,
    Observation,
    ObservationProvenance,
    Photometry,
    PipelineMetadata,
    ProcessedProducts,
    ScientificParameter,
    SourceContext,
    SourceObservation,
    Timing,
)
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver


Section = TypeVar("Section", bound=Record)


def _parse_nested(value: str) -> object:
    """Decode bounded JSON-compatible data without executing upstream text."""
    if len(value) > 65536:
        raise ValueError("serialized field exceeds 65536 characters")
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        try:
            tree = ast.parse(value.strip(), mode="eval")
            if sum(1 for _ in ast.walk(tree)) > 8192:
                raise ValueError("serialized literal exceeds node limit")
            parsed = ast.literal_eval(tree)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("invalid JSON or Python literal") from exc
    try:
        json.dumps(parsed, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("literal contains non-JSON values") from exc
    return parsed


def normalize(
    raw: SourceObservation,
    context: SourceContext,
    resolver: MetadataResolver,
    measurement: MeasurementMetadata | None = None,
) -> Observation:
    payload = raw.model_dump(exclude_unset=True)
    issues: dict[str, str] = {}
    locators: dict[str, str] = {}

    def project(section: str, model: type[Section]) -> Section:
        result = {}
        for key in model.model_fields:
            if key in {"radius_arcsec", "reported_radius_arcsec"} or key not in payload:
                continue
            target = f"{section}.{key}"
            locators[target] = key
            value = payload[key]
            if value is None or isinstance(value, str) and not value.strip():
                continue
            try:
                if key in ("id", "so_id", "source_id", "obs_id"):
                    if type(value) not in (int, str):
                        raise ValueError("expected a string or integer identifier")
                    value = str(value)
                if key in ("tags", "ai_params", "agent_analysis", "ai_quicklook_alert"):
                    if isinstance(value, str):
                        value = _parse_nested(value)
                if key == "obs_time":
                    if not isinstance(value, str) or len(value.strip()) <= 10:
                        raise ValueError("expected an ISO observation timestamp")
                    stamp = datetime.fromisoformat(value)
                    value = (
                        stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
                    ).isoformat()
                if isinstance(value, bool) and key not in (
                    "in_outburst",
                    "first_wxt_detection",
                    "simbad_edited",
                    "tags",
                    "agent_analysis",
                    "ai_params",
                    "ai_quicklook_alert",
                ):
                    raise ValueError("unexpected boolean")
                model.model_validate({key: value})
                result[key] = value
            except (ValueError, OverflowError, RecursionError) as exc:
                issues[target] = (
                    exc.errors()[0]["msg"]
                    if isinstance(exc, ValidationError)
                    else str(exc)
                )
        return model.model_validate(result)

    pipeline = project("pipeline", PipelineMetadata)
    instrument = pipeline.instrument or context.instrument
    if (
        pipeline.instrument
        and context.instrument
        and pipeline.instrument.upper() != context.instrument.upper()
    ):
        issues["pipeline.instrument"] = "row conflicts with source context"
        instrument = None
    metadata = resolver.resolve(
        context, instrument.upper() if instrument else None, measurement, issues
    )
    loc = project("localization", DetectionLocalization)
    if loc.ra is None or loc.dec is None:
        loc.ra = loc.dec = None
    unit = metadata["native_pos_err_unit"]
    if loc.pos_err is not None and isinstance(unit.value, str):
        factor = {"arcsec": 1, "arcmin": 60, "deg": 3600}[unit.value]
        radius = loc.pos_err * factor
        if math.isfinite(radius):
            loc.reported_radius_arcsec = ScientificParameter(
                value=radius,
                status="derived",
                evidence=f"pos_err × {factor} ({unit.evidence})",
                inputs=("localization.pos_err", "metadata.native_pos_err_unit"),
                assumptions=unit.assumptions,
            )
        else:
            issues["localization.reported_radius_arcsec"] = (
                "conversion exceeds finite range"
            )
    adopted = metadata.get("adopted_radius_arcsec")
    if adopted is not None:
        loc.radius_arcsec = ScientificParameter[Nonnegative].model_validate(
            adopted.model_dump() | {"inputs": ("metadata.adopted_radius_arcsec",)}
        )
    elif loc.reported_radius_arcsec is not None:
        loc.radius_arcsec = loc.reported_radius_arcsec.model_copy()
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return Observation(
        identity=project("identity", Identity),
        localization=loc,
        timing=project("timing", Timing),
        photometry=project("photometry", Photometry),
        activity=project("activity", Activity),
        classification=project("classification", Classification),
        quality=project("quality", DetectionQuality),
        products=project("products", ProcessedProducts),
        pipeline=pipeline,
        metadata=metadata,
        provenance=ObservationProvenance(
            context=context,
            policy_version=resolver.version,
            payload=payload,
            measurement_metadata=measurement.model_dump(mode="json", exclude_none=True)
            if measurement
            else {},
            locators=locators,
            quarantined=bool(
                issues.keys()
                & {"localization.ra", "localization.dec", "activity.frac_flux"}
            ),
            issues=issues,
            evidence_id="sha256:" + digest,
        ),
    )
