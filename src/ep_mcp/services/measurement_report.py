"""Combine existing EP validators without granting access to science products."""

import httpx
from pydantic import JsonValue

from ep_mcp.models.ep_api import (
    EPCapabilities,
    LiveEPAvailability,
    ProductManifestLookup,
    ProductReferenceQuery,
    TAReviewHistory,
)
from ep_mcp.models.measurement_report import (
    CandidateSource,
    EPMeasurementValidationReport,
    MeasurementFinding,
    ValidationStatus,
)
from ep_mcp.models.metadata_validation import MetadataStatus
from ep_mcp.models.observation import Observation
from ep_mcp.models.product_validation import Availability, Consistency
from ep_mcp.services.measurement_validation import validate_observation_metadata
from ep_mcp.services.product_validation import (
    manifest_scope_conflicts,
    probe_ep_product_availability,
    validate_ep_products,
)
from ep_mcp.services.product_manifest import ProductManifestService

METADATA_STATUS: dict[MetadataStatus, ValidationStatus] = {
    "confirmed": "validated",
    "policy_default": "policy_default",
    "derived": "validated",
    "inferred": "inferred",
    "unresolved": "unresolved",
    "invalid": "inconsistent",
}
CONSISTENCY_STATUS: dict[Consistency, ValidationStatus] = {
    "consistent": "validated",
    "inconsistent": "inconsistent",
    "insufficient_information": "unresolved",
}
AVAILABILITY_STATUS: dict[Availability, ValidationStatus] = {
    "available": "validated",
    "inaccessible": "inaccessible",
    "not_checked": "skipped",
    "not_found_or_inaccessible": "unresolved",
    "redirected": "unresolved",
    "head_unsupported": "unresolved",
    "unexpected_media_type": "unresolved",
    "rate_limited": "unresolved",
    "timeout": "unresolved",
    "unavailable": "unresolved",
}
AUTH_STATUS: dict[LiveEPAvailability, ValidationStatus] = {
    "disabled": "skipped",
    "missing_credential": "skipped",
    "available": "validated",
    "invalid_credential": "inaccessible",
    "authentication_failed": "inaccessible",
    "expired": "inaccessible",
    "revoked": "inaccessible",
    "denied": "inaccessible",
    "unavailable": "unresolved",
}


async def _manifest_evidence(
    observation: Observation | None,
    query: ProductReferenceQuery,
    service: ProductManifestService | None,
) -> tuple[ProductManifestLookup | None, MeasurementFinding]:
    finding = MeasurementFinding(status="unresolved", requires="public_manifest")
    if observation is None or observation.provenance.quarantined or observation.identity.obs_id is None:
        finding.detail = "A usable observation with a recorded ObsID is required for manifest validation."
        return None, finding
    conflicts = manifest_scope_conflicts(observation, query)
    if conflicts:
        finding.status = "inconsistent"
        finding.detail = "Manifest selectors disagree with the observation on " + ", ".join(conflicts) + "."
        return None, finding
    if service is None:
        finding.detail = "The public manifest service is unavailable."
        return None, finding
    lookup = await service.lookup(query)
    finding.evidence_pointer = "/product_manifest"
    finding.detail = lookup.detail
    if lookup.manifest is not None:
        if lookup.manifest.items:
            finding.status = "validated"
            finding.detail = "EP returned reference metadata for the requested observation selection."
        else:
            finding.detail = "EP returned an empty manifest page for the requested selection."
    elif lookup.status == "access_denied":
        finding.status = "inaccessible"
    return lookup, finding


async def validate_ep_measurements(
    observation: Observation | None,
    *,
    candidate_id: str | None = None,
    candidate_source: CandidateSource = "supplied",
    capabilities: EPCapabilities | None = None,
    check_availability: bool = False,
    ta_history: TAReviewHistory | dict[str, JsonValue] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    manifest_query: ProductReferenceQuery | None = None,
    manifest_service: ProductManifestService | None = None,
) -> EPMeasurementValidationReport:
    """Validate one captured observation with optional public manifest or HEAD checks."""
    capabilities = capabilities or EPCapabilities(
        candidate_mode="offline",
        local_candidate_snapshot=observation is not None,
        live_candidate_metadata="disabled",
    )
    used_live_lookup = candidate_source == "live"
    if observation is None:
        candidate_source = "missing"
    metadata = (
        validate_observation_metadata(observation) if observation is not None else None
    )
    products = (
        validate_ep_products(observation, ta_history=ta_history)
        if observation is not None
        else None
    )
    if products is not None and check_availability:
        products = await probe_ep_product_availability(products, transport=transport)

    auth = AUTH_STATUS[capabilities.live_candidate_metadata]
    findings: dict[str, MeasurementFinding] = {
        "candidate_record": MeasurementFinding(
            status="validated" if observation is not None else "unresolved",
            requires="tdic_token" if used_live_lookup else "local",
            evidence_pointer="/metadata/provenance" if metadata is not None else None,
            detail=None
            if observation is not None
            else "No candidate observation was available.",
        ),
        "live_candidate_metadata": MeasurementFinding(
            status=auth if used_live_lookup or auth != "validated" else "skipped",
            requires="tdic_token",
            evidence_pointer="/capabilities/live_candidate_metadata",
            detail="This report uses local input."
            if auth == "validated" and not used_live_lookup
            else None,
        ),
        "visual_quick_look_review": MeasurementFinding(
            status="skipped",
            detail="The report checks references and headers. Visual inspection is qualitative.",
        ),
    }
    for key, requirement in {
        "numerical_localization": "Requires matched numerical image and astrometric calibration.",
        "numerical_light_curve": "Requires matched time bins, time scale, exposure and background.",
        "numerical_spectrum": "Requires matched spectra, response, background and flux calibration.",
    }.items():
        findings[key] = MeasurementFinding(
            status="skipped",
            requires="authorized_processed_product",
            detail=requirement,
        )
    if metadata is None:
        findings["metadata_fields"] = MeasurementFinding(
            status="skipped", requires="local"
        )
    else:
        for name, check in metadata.checks.items():
            path = name.replace("~", "~0").replace("/", "~1")
            findings[f"metadata_fields.{name}"] = MeasurementFinding(
                status=METADATA_STATUS[check.status],
                evidence_pointer=f"/metadata/checks/{path}",
            )

    findings["cross_product_consistency"] = MeasurementFinding(
        status=CONSISTENCY_STATUS[products.consistency]
        if products is not None
        else "skipped",
        requires="local",
        evidence_pointer="/cross_product" if products is not None else None,
    )
    findings["ta_history"] = MeasurementFinding(
        status=CONSISTENCY_STATUS[products.ta_history.consistency]
        if products is not None and products.ta_history.schema_status != "not_supplied"
        else "skipped",
        requires="authorized_ta_capture",
        evidence_pointer="/cross_product/ta_history" if products is not None else None,
        detail="An authorized local TA capture is required for schema and row checks."
        if ta_history is None
        else None,
    )
    if products is None:
        findings["anonymous_availability"] = MeasurementFinding(
            status="skipped",
            requires="anonymous_head",
            detail="No candidate reference was available.",
        )
    else:
        for field, product in products.products.items():
            path = f"/cross_product/products/{field}"
            scope_status = CONSISTENCY_STATUS[product.consistency]
            if product.url_status == "missing" and scope_status != "inconsistent":
                scope_status = "skipped"
            findings[f"references.{field}"] = MeasurementFinding(
                status=scope_status,
                requires="local",
                evidence_pointer=path,
            )
            availability_status = AVAILABILITY_STATUS[product.availability.status]
            detail = None
            if availability_status == "skipped":
                detail = (
                    "Anonymous HEAD was not requested."
                    if not check_availability
                    else "No eligible URL or probe transport was available."
                )
            findings[f"availability.{field}"] = MeasurementFinding(
                status=availability_status,
                requires="anonymous_head",
                evidence_pointer=f"{path}/availability",
                detail=detail,
            )

    manifest = None
    if manifest_query is not None:
        manifest, findings["product_manifest"] = await _manifest_evidence(
            observation, manifest_query, manifest_service
        )

    return EPMeasurementValidationReport(
        candidate_id=observation.identity.id
        if observation is not None
        else candidate_id,
        candidate_source=candidate_source,
        synthetic=(
            observation.provenance.context.synthetic
            or (manifest is not None and manifest.manifest is not None and manifest.synthetic)
            if observation is not None
            else None
        ),
        outcome="inconsistent"
        if any(check.status == "inconsistent" for check in findings.values())
        else "partial",
        capabilities=capabilities.model_copy(deep=True),
        anonymous_availability_requested=check_availability,
        metadata=metadata,
        cross_product=products,
        product_manifest=manifest,
        findings=findings,
    )
