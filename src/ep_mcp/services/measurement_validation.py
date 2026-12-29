"""Audit EP candidate metadata locally without contacting a provider."""

import math
from importlib.resources import files

from pydantic import JsonValue, ValidationError

from ep_mcp.models.metadata_validation import (
    InputPresence,
    MetadataCheck,
    MetadataStatus,
    MetadataValidationReport,
)
from ep_mcp.models.observation import Observation, SourceContext, SourceObservation
from ep_mcp.services.ep_products import so_id_evidence
from ep_mcp.services.metadata import (
    ARCSEC_PER_UNIT,
    DECLARED_METADATA,
    EXPOSURE_UNIT,
    MeasurementMetadata,
    MetadataResolver,
)
from ep_mcp.services.normalize import native_key, normalize, payload_evidence_id

RAW_FIELDS = {
    "identity.id": None,
    "identity.so_id": None,
    "identity.source_id": None,
    "identity.obs_id": None,
    "identity.index_in_det": None,
    "pipeline.instrument": None,
    "pipeline.detnam": None,
    "pipeline.version": None,
    "localization.ra": "deg",
    "localization.dec": "deg",
    "localization.r_ra": "deg",
    "localization.r_dec": "deg",
    "localization.r_sep": "arcsec",
    "localization.pos_err": None,
    "photometry.flux": None,
    "activity.frac_flux": "%",
    "timing.exp_time": EXPOSURE_UNIT,
    "timing.obs_time": "UTC",
}
REQUIRES_CONVENTION = {
    "localization.ra": "coordinate_reference",
    "localization.dec": "coordinate_reference",
    "localization.r_ra": "coordinate_reference",
    "localization.r_dec": "coordinate_reference",
    "photometry.flux": "flux_unit",
    "timing.exp_time": "exposure_unit",
    "timing.obs_time": "observation_time_scale",
}
IDENTIFIER_FIELDS = {
    "identity.id",
    "identity.so_id",
    "identity.source_id",
    "identity.obs_id",
}


def _presence(data: dict[str, JsonValue], key: str) -> InputPresence:
    if key not in data:
        return "missing"
    value = data[key]
    if value is None:
        return "null"
    return "blank" if isinstance(value, str) and not value.strip() else "present"


def _audit(
    observation: Observation, schema_issues: dict[str, str]
) -> MetadataValidationReport:
    source = observation.provenance
    payload = source.payload
    declared = source.measurement_metadata
    issues = source.issues | schema_issues
    evidence = f"{source.context.serializer} row {source.evidence_id}"
    projected: dict[str, dict[str, JsonValue]] = observation.model_dump(
        mode="json",
        include={
            "identity",
            "localization",
            "pipeline",
            "photometry",
            "activity",
            "timing",
        },
    )
    checks: dict[str, MetadataCheck] = {}
    provenance_errors: list[str] = []

    for target, default_unit in RAW_FIELDS.items():
        section, key = target.split(".")
        value = projected[section][key]
        key = native_key(source.context, key)
        expected_native = payload.get(key)
        derived_so = False
        if target == "identity.so_id":
            key, expected_native = so_id_evidence(payload, source.context)
            derived_so = key in ("records", "ta_records_url", "url")
        presence = _presence(payload, key)
        convention = REQUIRES_CONVENTION.get(target)
        convention_issue = issues.get(f"metadata.{convention}") if convention else None
        issue = issues.get(target) or (
            convention_issue if presence == "present" else None
        )
        if target in IDENTIFIER_FIELDS and issue is None:
            expected = str(expected_native) if presence == "present" else None
            if (
                value != expected
                or presence == "present"
                and type(expected_native) not in (int, str)
            ):
                issue = "normalized identifier disagrees with the original field"
        if source.locators.get(target) != (key if key in payload else None):
            provenance_errors.append(f"incorrect source locator for {target}")
        unit = default_unit
        if target == "localization.pos_err" or target == "photometry.flux":
            unit_key = (
                "native_pos_err_unit"
                if target == "localization.pos_err"
                else "flux_unit"
            )
            parameter = observation.metadata.get(unit_key)
            if parameter and isinstance(parameter.value, str):
                unit = parameter.value
        if convention_issue:
            unit = None
        checks[target] = MetadataCheck(
            status="invalid"
            if issue
            else ("derived" if derived_so else "confirmed")
            if value is not None
            else "unresolved",
            presence=presence,
            value=value if issue is None else None,
            unit=unit,
            locator=f"payload.{key}" if key in payload else None,
            evidence=issue or ("SO identifier corroborated by a recognized TDIC link in the source row."
                               if derived_so else evidence),
        )

    keys = (
        observation.metadata.keys()
        | set(DECLARED_METADATA)
        | declared.keys()
        | {"evidence"}
    )
    for key in sorted(keys):
        # An accepted override may have an explanatory provenance issue even though it is valid.
        target = f"metadata.{key}"
        parameter = observation.metadata.get(key)
        issue = schema_issues.get(target)
        if parameter is None or parameter.status == "unknown":
            issue = issue or issues.get(target)
        unit = {
            "adopted_radius_arcsec": "arcsec",
            "flux_energy_band_kev": "keV",
            "physical_duration": "s",
            "pos_err_containment_probability": "probability",
        }.get(key)
        value = (
            parameter.value
            if parameter
            else declared.get(key)
            if key == "evidence"
            else None
        )
        attribution = parameter.evidence if parameter else evidence
        if key == "exposure_unit" and parameter is None:
            value, attribution = (
                EXPOSURE_UNIT,
                "TDIC 0.1.0 NotebookQuickToolSO.exp_time",
            )
        if key == "flux_energy_band_kev" and value is not None:
            try:
                MeasurementMetadata.model_validate(
                    {
                        "evidence": attribution,
                        "flux_energy_band_kev": value,
                    }
                )
            except ValidationError:
                issue = issue or "expected finite, positive, increasing energy bounds"
        inferred = parameter is not None and parameter.status == "inferred"
        status: MetadataStatus
        if issue:
            status = "invalid"
        elif inferred:
            status = "inferred"
        elif value is None:
            status = "unresolved"
        elif parameter and parameter.status == "policy_default":
            status = "policy_default"
        else:
            status = (
                "derived"
                if parameter and parameter.status == "derived"
                else "confirmed"
            )
        checks[target] = MetadataCheck(
            status=status,
            presence=_presence(declared, key),
            value=value if status not in {"inferred", "invalid"} else None,
            inferred_value=value if status == "inferred" else None,
            unit=unit,
            locator=f"measurement_metadata.{key}" if key in declared else None,
            evidence=issue or attribution,
            inputs=parameter.inputs if parameter else (),
            assumptions=parameter.assumptions if parameter else (),
        )

    reported = observation.localization.reported_radius_arcsec
    error_issue = issues.get("localization.reported_radius_arcsec")
    if checks["localization.pos_err"].presence == "present":
        error_issue = (
            error_issue
            or issues.get("localization.pos_err")
            or issues.get("metadata.native_pos_err_unit")
        )
    pos_err = observation.localization.pos_err
    native_unit = checks["metadata.native_pos_err_unit"].value
    factor = ARCSEC_PER_UNIT.get(native_unit) if isinstance(native_unit, str) else None
    expected_radius = (
        pos_err * factor if pos_err is not None and factor is not None else None
    )
    if (reported.value if reported else None) != expected_radius or (
        expected_radius is not None and not math.isfinite(expected_radius)
    ):
        error_issue = (
            error_issue
            or "reported radius disagrees with native positional-error normalization"
        )
    checks["localization.reported_radius_arcsec"] = MetadataCheck(
        status="invalid" if error_issue else "derived" if reported else "unresolved",
        presence=_presence(payload, "pos_err"),
        value=reported.value if reported and not error_issue else None,
        unit="arcsec",
        locator="payload.pos_err" if "pos_err" in payload else None,
        evidence=error_issue or (reported.evidence if reported else evidence),
        inputs=reported.inputs if reported else (),
        assumptions=reported.assumptions if reported else (),
    )

    if source.evidence_id != payload_evidence_id(payload):
        provenance_errors.append("row digest disagrees with the native payload")
    if not all(
        value.strip()
        for value in (
            source.context.origin,
            source.context.release,
            source.policy_version,
        )
    ):
        provenance_errors.append(
            "origin, release and policy version must be attributed"
        )
    if source.api and (
        observation.identity.id is not None
        and source.api.record_id != observation.identity.id
        or source.api.revision != observation.pipeline.version
    ):
        provenance_errors.append(
            "API provenance disagrees with the candidate key or revision"
        )
    checks["provenance"] = MetadataCheck(
        status="invalid" if provenance_errors else "confirmed",
        presence="present",
        value=None if provenance_errors else source.evidence_id,
        evidence=". ".join(provenance_errors) if provenance_errors else evidence,
    )
    return MetadataValidationReport(
        checks=checks, provenance=source.model_copy(deep=True)
    )


def validate_observation_metadata(observation: Observation) -> MetadataValidationReport:
    """Audit an existing normalized observation, including its original provenance."""
    return _audit(observation, {})


def validate_ep_metadata(
    row: SourceObservation,
    context: SourceContext,
    measurement: MeasurementMetadata | dict[str, JsonValue] | None = None,
    *,
    resolver: MetadataResolver | None = None,
) -> MetadataValidationReport:
    """Validate local EP metadata with the packaged policy unless explicitly overridden."""
    if resolver is None:
        resolver = MetadataResolver(
            files("ep_mcp.services").joinpath("data/scientific_defaults.yaml")
        )
    invalid: dict[str, str] = {}
    declared = measurement
    if isinstance(measurement, dict):
        try:
            declared = MeasurementMetadata.model_validate(measurement)
        except ValidationError as exc:
            rejected = {str(error["loc"][0]): error["msg"] for error in exc.errors()}
            invalid = {f"metadata.{key}": message for key, message in rejected.items()}
            accepted = {
                key: value for key, value in measurement.items() if key not in rejected
            }
            declared = (
                MeasurementMetadata.model_validate(accepted)
                if "evidence" not in rejected
                else None
            )
            if "evidence" in rejected:
                invalid.update(
                    {
                        f"metadata.{key}": "metadata requires attributed evidence"
                        for key, value in measurement.items()
                        if value is not None and key not in rejected
                    }
                )
    assert not isinstance(declared, dict)
    observation = normalize(row, context, resolver, declared)
    if isinstance(measurement, dict):
        observation.provenance.measurement_metadata = measurement.copy()
    return _audit(observation, invalid)
