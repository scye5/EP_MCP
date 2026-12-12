"""Validate EP quick-look references and compare their scopes with a local snapshot."""

import re
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import JsonValue, ValidationError

from ep_mcp.adapters.ep_public import PublicEPProductProbe
from ep_mcp.models.ep_api import ProductReferenceQuery, TAReviewHistory
from ep_mcp.models.observation import NativeID, Observation, ProductReference
from ep_mcp.models.product_validation import (
    VALIDATION_FIELDS,
    Consistency,
    CrossProductValidation,
    ProductScope,
    ProductValidation,
    TAValidation,
    ValidationField,
)
from ep_mcp.services.ep_products import (
    SO_PAGE,
    TA_JSON,
    TA_PAGE,
    ep_link_path,
    parse_product_url,
    preview_references,
    snapshot_so_id,
)

SCOPE_FIELDS = tuple(ProductScope.model_fields)
DETECTOR = re.compile(r"CMOS([0-9]{1,2})")


def _compare(
    expected: ProductScope, reported: ProductScope, *, excel_padding: bool
) -> list[str]:
    differences = []
    for key in SCOPE_FIELDS:
        left, right = getattr(expected, key), getattr(reported, key)
        if left is None or right is None or str(left) == str(right):
            continue
        if key == "detnam":
            first, second = DETECTOR.fullmatch(left), DETECTOR.fullmatch(right)
            if first and second and int(first[1]) == int(second[1]):
                continue
        if (
            key == "obs_id"
            and excel_padding
            and (
                left.isascii()
                and left.isdecimal()
                and right.isascii()
                and right.isdecimal()
                and int(left) == int(right)
            )
        ):
            continue
        differences.append(key)
    return differences


def _known_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and value.isprintable()
        or type(value) is int
        and value >= 0
    )


def manifest_scope_conflicts(
    observation: Observation, query: ProductReferenceQuery
) -> list[str]:
    """Compare a requested manifest with the known observation and pipeline selectors."""
    expected, _ = _scope(observation)
    conflicts = _compare(
        expected,
        ProductScope(obs_id=query.obs_id, detnam=query.detnam, version=query.version),
        excel_padding=False,
    )
    instrument = observation.pipeline.instrument or observation.provenance.context.instrument
    if (
        instrument is not None
        and instrument.upper() in ("FXT", "WXT")
        and query.instrument is not None
        and instrument.upper() != query.instrument
    ):
        conflicts.append("instrument")
    return conflicts


def _scope(observation: Observation) -> tuple[ProductScope, list[str]]:
    so_id = snapshot_so_id(observation)
    path = ep_link_path(observation.products.url)
    page = SO_PAGE.fullmatch(path) if path else None
    findings = []
    if page and so_id is not None and page[1] != str(so_id):
        findings.append("SO detail page identifies a different SourceObservation.")
    return ProductScope(
        candidate_id=observation.identity.id,
        so_id=so_id if so_id is not None else page[1] if page else None,
        source_id=observation.identity.source_id,
        obs_id=observation.identity.obs_id,
        detnam=observation.pipeline.detnam,
        version=observation.pipeline.version,
        index_in_det=observation.identity.index_in_det,
    ), findings


def _has_value(value: JsonValue) -> bool:
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _ta_history_link(value: JsonValue) -> bool:
    if not isinstance(value, str):
        return False
    try:
        path = urlsplit(value).path
    except ValueError:
        return False
    return bool(TA_PAGE.fullmatch(path) or TA_JSON.fullmatch(path))


def _check_reference(
    observation: Observation,
    reference: ProductReference,
    field: ValidationField,
    scope: ProductScope,
    *,
    excel_padding: bool,
) -> ProductValidation:
    payload = observation.provenance.payload
    source_field: str = field
    raw = payload.get(field)
    review_page = None
    if field == "ta_records_url" and not _has_value(raw):
        if _ta_history_link(payload.get("records")):
            source_field = "records"
            raw = payload.get("records")
            path = ep_link_path(raw if isinstance(raw, str) else None)
            review_page = TA_PAGE.fullmatch(path) if path else None

    original = raw.get("url") if isinstance(raw, dict) else raw
    original_url = original if isinstance(original, str) else None
    if not _has_value(raw) and reference.url:
        original_url = reference.url
    selected_url = reference.url if review_page else original_url
    link = parse_product_url(field, selected_url)
    findings: list[str] = []
    supplied = None
    malformed = False
    if isinstance(raw, dict):
        try:
            supplied_reference = ProductReference.model_validate(raw)
        except ValidationError:
            findings.append("Original product reference metadata is malformed.")
            malformed = True
        else:
            supplied = ProductScope.model_validate(
                supplied_reference, from_attributes=True
            )
            for key in _compare(scope, supplied, excel_padding=excel_padding):
                findings.append(
                    f"Original product metadata disagrees with the snapshot {key}."
                )
            if supplied_reference.field != field:
                findings.append(
                    "Original reference specifies a different product field."
                )
            if (
                supplied_reference.synthetic is not None
                and supplied_reference.synthetic
                != observation.provenance.context.synthetic
            ):
                findings.append(
                    "Original reference and snapshot have different synthetic labels."
                )
    if not review_page and reference.url and selected_url != reference.url:
        findings.append("Normalized reference differs from the original URL.")
    link_scope = (
        ProductScope(
            so_id=link.so_id,
            obs_id=link.obs_id,
            detnam=link.detnam,
            version=link.version,
            index_in_det=link.index_in_det,
        )
        if link
        else None
    )
    if review_page and scope.so_id is not None and review_page[1] != str(scope.so_id):
        findings.append("TA review page identifies a different SourceObservation.")
    if field == "ta_records_url" and source_field == field and link is not None:
        other_path = ep_link_path(observation.products.records)
        if other_path:
            other_ta = TA_PAGE.fullmatch(other_path) or TA_JSON.fullmatch(other_path)
            if other_ta and other_ta[1] != link.so_id:
                findings.append(
                    "The original TA JSON URL and records link identify different SOs."
                )

    if link_scope is not None:
        product_scope = ProductScope.model_validate(reference, from_attributes=True)
        for label, actual, expected in (
            ("Reference metadata", product_scope, scope),
            ("URL", link_scope, scope),
            ("URL", link_scope, product_scope),
            ("URL", link_scope, supplied),
        ):
            if expected is not None:
                for key in _compare(expected, actual, excel_padding=excel_padding):
                    finding = f"{label} disagrees on {key}."
                    if finding not in findings:
                        findings.append(finding)
    url_status: Literal["valid", "invalid", "missing"]
    if link:
        url_status = "valid"
    elif not review_page and (_has_value(original) or reference.url or malformed):
        url_status = "invalid"
        findings.append("URL is outside the allowed EP origin or product route.")
    else:
        url_status = "missing"

    required: tuple[str, ...] = (
        ("candidate_id", "so_id")
        if field == "ta_records_url"
        else ("candidate_id", "obs_id", "detnam", "version")
    )
    if field in ("light_curve_url", "spectrum_url"):
        required += ("index_in_det",)
    unknown = [key for key in required if getattr(scope, key) is None]
    consistency: Consistency
    if findings:
        consistency = "inconsistent"
    elif link and not unknown:
        consistency = "consistent"
    else:
        consistency = "insufficient_information"
        if link and unknown:
            findings.append(
                "Snapshot keys unavailable for comparison (" + ", ".join(unknown) + ")."
            )

    return ProductValidation(
        reference=reference,
        source_field=source_field,
        original_url=original_url,
        reference_origin="derived"
        if review_page and link
        else "provided"
        if selected_url or (_has_value(original) or malformed) and not review_page
        else "missing",
        url_status=url_status,
        link_scope=link_scope,
        declared_scope=supplied,
        consistency=consistency,
        findings=findings,
    )


def _validate_ta(
    supplied: TAReviewHistory | dict[str, JsonValue] | None,
    scope: ProductScope,
    link_scope: ProductScope | None,
    *,
    synthetic: bool,
    excel_padding: bool,
) -> TAValidation:
    if supplied is None:
        return TAValidation(
            schema_status="not_supplied", consistency="insufficient_information"
        )
    try:
        history = TAReviewHistory.model_validate(supplied)
    except ValidationError:
        return TAValidation(
            schema_status="invalid",
            consistency="inconsistent",
            findings=["TA capture does not match the review-history schema."],
        )
    history_scope = ProductScope.model_validate(history, from_attributes=True)
    invalid = not all(_known_id(key) for key in (history.candidate_id, history.so_id))
    if history.source_id is not None and not _known_id(history.source_id):
        invalid = True
    issues = [
        f"TA capture disagrees with snapshot {key}."
        for key in _compare(scope, history_scope, excel_padding=excel_padding)
    ]
    incomplete = []
    if scope.candidate_id is None or scope.so_id is None and link_scope is None:
        incomplete.append(
            "The candidate or SO key is unavailable for matching the TA capture."
        )
    if link_scope and link_scope.so_id != str(history.so_id):
        issues.append("TA URL and capture identify different SourceObservations.")
    source = parse_product_url("ta_records_url", history.provenance.source_url)
    if source and source.so_id != str(history.so_id):
        issues.append("TA capture provenance identifies a different SourceObservation.")
    if history.synthetic != synthetic:
        issues.append("TA capture and candidate have different synthetic labels.")

    record_ids: set[str] = set()
    for index, row in enumerate(history.records):
        label = f"TA row {index + 1}"
        reviewer = row.ta.get("id") if row.ta else None
        if any(
            key is not None and not _known_id(key)
            for key in (row.id, row.src_id, row.ta_id, reviewer)
        ) or (
            row.ta is not None
            and any(
                value is not None and not isinstance(value, str)
                for value in (row.ta.get("name"), row.ta.get("email"))
            )
        ):
            invalid = True
            issues.append(f"{label} has invalid identifier or reviewer field types.")
        elif (
            row.ta_id is not None
            and reviewer is not None
            and str(row.ta_id) != str(reviewer)
        ):
            issues.append(f"{label} reviewer identifiers disagree.")
        if row.id is None:
            incomplete.append(f"{label} has no review record identifier.")
        elif str(row.id) in record_ids:
            issues.append(f"{label} repeats a review record identifier.")
        else:
            record_ids.add(str(row.id))
        current_source = (
            scope.source_id if scope.source_id is not None else history.source_id
        )
        if (
            row.src_id is not None
            and current_source is not None
            and str(row.src_id) != str(current_source)
        ):
            incomplete.append(
                f"{label} source association differs from the candidate snapshot."
            )

    if invalid and not issues:
        issues.append("TA capture has invalid envelope identifiers.")
    return TAValidation(
        schema_status="invalid" if invalid else "valid",
        consistency="inconsistent"
        if issues or invalid
        else "insufficient_information"
        if incomplete
        else "consistent",
        record_count=len(history.records),
        scope=history_scope,
        provenance=history.provenance.model_copy(deep=True),
        findings=issues + incomplete,
    )


def validate_ep_products(
    observation: Observation,
    *,
    ta_history: TAReviewHistory | dict[str, JsonValue] | None = None,
) -> CrossProductValidation:
    """Compare local metadata and optional authorized TA history without network access."""
    scope, findings = _scope(observation)
    provenance = observation.provenance
    excel_padding = (
        provenance.table is not None
        and provenance.table.sheet is not None
        and type(provenance.payload.get("obs_id")) is int
    )
    refs = {reference.field: reference for reference in preview_references(observation)}
    results = {
        field: _check_reference(
            observation, refs[field], field, scope, excel_padding=excel_padding
        )
        for field in VALIDATION_FIELDS
    }
    seen: dict[str, NativeID] = {}
    for result in results.values():
        for reported in (result.link_scope, result.declared_scope):
            if reported is None:
                continue
            for key in SCOPE_FIELDS:
                value = getattr(reported, key)
                if value is not None:
                    seen.setdefault(key, value)
            for key in _compare(
                ProductScope.model_validate(seen), reported, excel_padding=excel_padding
            ):
                finding = f"Product references disagree on {key}."
                if finding not in findings:
                    findings.append(finding)
    ta = _validate_ta(
        ta_history,
        scope,
        results["ta_records_url"].link_scope,
        synthetic=provenance.context.synthetic,
        excel_padding=excel_padding,
    )
    if ta.scope is not None:
        for key in _compare(
            ProductScope.model_validate(seen), ta.scope, excel_padding=excel_padding
        ):
            findings.append(f"Product references and TA capture disagree on {key}.")
    states = [
        result.consistency
        for result in results.values()
        if result.url_status != "missing" or result.findings
    ]
    if ta_history is not None:
        states.append(ta.consistency)
    consistency: Consistency = (
        "inconsistent"
        if findings or "inconsistent" in states
        else "insufficient_information"
        if not states or "insufficient_information" in states
        else "consistent"
    )
    return CrossProductValidation(
        scope=scope,
        products=results,
        ta_history=ta,
        consistency=consistency,
        findings=findings,
        provenance=provenance.model_copy(deep=True),
    )


async def probe_ep_product_availability(
    report: CrossProductValidation,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> CrossProductValidation:
    """Add anonymous HEAD findings for eligible references, leaving consistency intact."""
    result = report.model_copy(deep=True)
    async with PublicEPProductProbe(transport=transport) as probe:
        if not result.provenance.context.synthetic or probe.synthetic:
            for field, product in result.products.items():
                url = product.reference.url
                if (
                    url
                    and product.url_status == "valid"
                    and product.consistency != "inconsistent"
                ):
                    product.availability = await probe.check(field, url)
    return result
