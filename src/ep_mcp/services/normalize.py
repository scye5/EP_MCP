"""Project a processed detection while retaining every native field and invalid value."""

import ast
import hashlib
import json
import math
import re
from datetime import UTC, datetime

from typing import TypeVar

from pydantic import JsonValue, ValidationError

from ep_mcp.models import Provenance, Record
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
from ep_mcp.services.ep_products import bind_product_references, so_id_evidence
from ep_mcp.services.metadata import (
    ARCSEC_PER_UNIT,
    MeasurementMetadata,
    MetadataResolver,
)


Section = TypeVar("Section", bound=Record)
UTC_OFFSET = re.compile(
    r"[+-][0-9]{2}(?::?([0-9]{2}))?(?::?([0-9]{2}))?(?:[.,][0-9]+)?$"
)


def payload_evidence_id(payload: dict[str, JsonValue]) -> str:
    """Hash the original row with the canonical EP payload encoding."""
    return (
        "sha256:"
        + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    )


def _observation_timestamp(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise ValueError("expected an ISO observation timestamp")
    normalized = value.replace(" ", "T", 1)
    _, separator, time = normalized.partition("T")
    if not separator:
        raise ValueError("expected an ISO observation timestamp")
    offset = UTC_OFFSET.search(time)
    if offset and any(part is not None and int(part) >= 60 for part in offset.groups()):
        raise ValueError("UTC offset minutes and seconds must be below 60")
    stamp = datetime.fromisoformat(normalized)
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).isoformat()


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


def native_key(context: SourceContext, key: str) -> str:
    """Map the detail projection without inserting aliases into the native payload."""
    if context.serializer == "TDICSourceObservation":
        return {"id": "so_id", "obs_time": "obs_start", "significance": "src_significance"}.get(
            key, key
        )
    return key


def normalize(
    raw: SourceObservation,
    context: SourceContext,
    resolver: MetadataResolver,
    measurement: MeasurementMetadata | None = None,
    *,
    api: Provenance | None = None,
) -> Observation:
    payload = raw.model_dump(exclude_unset=True)
    issues: dict[str, str] = {}
    locators: dict[str, str] = {}

    def project(section: str, model: type[Section]) -> Section:
        result = {}
        for key in model.model_fields:
            field = native_key(context, key)
            value = payload.get(field)
            if section == "identity" and key == "so_id":
                field, value = so_id_evidence(payload, context)
            if key in {"radius_arcsec", "reported_radius_arcsec"} or field not in payload:
                continue
            target = f"{section}.{key}"
            locators[target] = field
            if value is None or isinstance(value, str) and not value.strip():
                continue
            try:
                if key in ("id", "so_id", "source_id", "obs_id"):
                    if type(value) not in (int, str):
                        raise ValueError("expected a string or integer identifier")
                    if isinstance(value, int) and value < 0:
                        raise ValueError("expected a nonnegative integer identifier")
                    value = str(value)
                    if value != value.strip() or not value.isprintable():
                        raise ValueError(
                            "identifier contains padding or control characters"
                        )
                if key in ("tags", "ai_params", "agent_analysis", "ai_quicklook_alert"):
                    if isinstance(value, str):
                        value = _parse_nested(value)
                if key == "obs_time":
                    value = _observation_timestamp(value)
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
    if loc.ra is None or loc.dec is None or "metadata.coordinate_reference" in issues:
        loc.ra = loc.dec = None
    if "metadata.coordinate_reference" in issues:
        loc.r_ra = loc.r_dec = None
    unit = metadata["native_pos_err_unit"]
    if loc.pos_err is not None and isinstance(unit.value, str):
        factor = ARCSEC_PER_UNIT[unit.value]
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
    timing = project("timing", Timing)
    if "metadata.observation_time_scale" in issues:
        timing.obs_time = None
    if "metadata.exposure_unit" in issues:
        timing.exp_time = None
    photometry = project("photometry", Photometry)
    if "metadata.flux_unit" in issues:
        photometry.flux = None
    observation = Observation(
        identity=project("identity", Identity),
        localization=loc,
        timing=timing,
        photometry=photometry,
        activity=project("activity", Activity),
        classification=project("classification", Classification),
        quality=project("quality", DetectionQuality),
        products=project("products", ProcessedProducts),
        pipeline=pipeline,
        metadata=metadata,
        provenance=ObservationProvenance(
            api=api.model_copy(update={"revision": pipeline.version})
            if api is not None
            else None,
            context=context,
            policy_version=resolver.version,
            payload=payload,
            measurement_metadata=measurement.model_dump(mode="json", exclude_unset=True)
            if measurement
            else {},
            locators=locators,
            quarantined=bool(
                issues.keys()
                & {
                    "localization.ra",
                    "localization.dec",
                    "activity.frac_flux",
                    "metadata.coordinate_reference",
                }
            ),
            issues=issues,
            evidence_id=payload_evidence_id(payload),
        ),
    )
    bind_product_references(observation)
    return observation
