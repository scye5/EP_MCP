"""Associate EP reference URLs with their source rows without opening the links."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import JsonValue

from ep_mcp.models import Provenance
from ep_mcp.models.observation import (
    PRODUCT_TYPES,
    NativeID,
    Observation,
    ProductField,
    ProductReference,
    SourceContext,
)

TDIC_ORIGIN = "https://ep.bao.ac.cn"
TA_JSON_PATH = "/ep/api/datacenter/so/{id}/ta_records"
TA_PAGE = re.compile(r"/ep/data_center/ta_records/([0-9]{1,160})/?")
TA_JSON = re.compile(r"/ep/api/datacenter/so/([0-9]{1,160})/ta_records")
SO_PAGE = re.compile(r"/ep/data_center/wxt_source_candidate/([0-9]{1,160})/?")
QUICK_LOOK_ROUTES = {
    "image_url": "image",
    "light_curve_url": "lc",
    "spectrum_url": "spectrum",
}
QUICK_LOOK_PATH = "/ep/data_center/obsevation_data/quick_look"
PREVIEW_FIELDS: tuple[ProductField, ...] = (
    "url",
    "image_url",
    "light_curve_url",
    "spectrum_url",
    "records",
    "ta_records_url",
)


def _native_id(value: JsonValue) -> NativeID | None:
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def so_id_evidence(
    payload: dict[str, JsonValue], context: SourceContext,
) -> tuple[str, JsonValue]:
    """Prefer the native SO field, then documented aliases or corroborated EP links."""
    explicit = payload.get("so_id")
    if explicit is not None and not (isinstance(explicit, str) and not explicit.strip()):
        return "so_id", explicit
    candidate = _native_id(payload.get("id"))
    if context.serializer == "NotebookQuickToolSO" and candidate is not None:
        return "id", candidate
    links: list[tuple[str, str]] = []
    for field, patterns in (
        ("ta_records_url", (TA_JSON,)),
        ("records", (TA_PAGE, TA_JSON)),
        ("url", (SO_PAGE,)),
    ):
        value = payload.get(field)
        path = ep_link_path(value) if isinstance(value, str) else None
        for pattern in patterns:
            if path and (match := pattern.fullmatch(path)):
                links.append((field, match[1]))
                break
    ids = {value for _, value in links}
    if len(ids) == 1 and (len(links) > 1 or str(candidate) in ids):
        return links[0]
    return "so_id", explicit


def snapshot_so_id(observation: Observation) -> NativeID | None:
    """Read the SO key from the retained row using the normalization rules."""
    _, value = so_id_evidence(observation.provenance.payload, observation.provenance.context)
    return _native_id(value)


@dataclass(frozen=True)
class ProductURL:
    """Keys actually encoded in a recognized reference URL."""

    path: str
    obs_id: str | None = None
    detnam: str | None = None
    version: str | None = None
    index_in_det: int | None = None
    so_id: str | None = None


def ep_link_path(url: str | None) -> str | None:
    """Accept HTTPS at the exact TDIC origin or a root-relative TDIC path."""
    if (
        not url
        or len(url) > 1024
        or any(char in url for char in "\\?#")
        or any(char.isspace() or not char.isprintable() for char in url)
    ):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme == "https" and parsed.netloc.lower() in (
        "ep.bao.ac.cn",
        "ep.bao.ac.cn:443",
    ):
        return parsed.path
    if not parsed.scheme and url.startswith("/") and not url.startswith("//"):
        return parsed.path
    return None


def parse_product_url(field: ProductField, url: str | None) -> ProductURL | None:
    """Recognize just the observed preview and documented TA JSON routes."""
    path = ep_link_path(url)
    if path is None:
        return None
    if field == "ta_records_url":
        ta_match = TA_JSON.fullmatch(path)
        return ProductURL(path, so_id=ta_match[1]) if ta_match else None
    route = QUICK_LOOK_ROUTES.get(field)
    if route is None:
        return None
    index = r"(?P<index>[0-9]{1,10})/" if field != "image_url" else ""
    match = re.fullmatch(
        rf"{QUICK_LOOK_PATH}/{route}/(?P<obs>[0-9]{{11}})/"
        rf"(?P<detector>CMOS[0-9]{{1,2}})/{index}(?P<version>[A-Za-z0-9_-]{{1,16}})",
        path,
    )
    if match is None:
        return None
    return ProductURL(
        path,
        obs_id=match["obs"],
        detnam=match["detector"],
        version=match["version"],
        index_in_det=int(match["index"]) if index else None,
    )


def _reference(
    observation: Observation,
    field: ProductField,
    url: str | None,
    *,
    native_field: str | None = None,
    derived: bool = False,
    linked_so_id: NativeID | None = None,
) -> ProductReference:
    source = observation.provenance
    payload = source.payload
    native_field = native_field or field
    evidence = source.api
    if evidence is None:
        evidence = Provenance(
            evidence_id=source.evidence_id,
            provider=source.context.origin,
            record_id=observation.identity.id or source.evidence_id,
            retrieved_at=source.context.retrieved_at,
            revision=observation.pipeline.version,
            release=source.context.release,
            field_locator=native_field,
            extraction_method=f"{source.context.serializer} product link",
        )
    else:
        evidence = evidence.model_copy(
            update={"field_locator": f"{evidence.field_locator}/{native_field}"}
        )
    if derived:
        evidence.extraction_method += (
            "; documented TA JSON route from review-history link"
        )

    obs_id = observation.identity.obs_id
    detnam = observation.pipeline.detnam
    version = observation.pipeline.version
    link = parse_product_url(field, url)
    if link and field in QUICK_LOOK_ROUTES:
        scope = (obs_id, detnam, version)
        linked = (link.obs_id, link.detnam, link.version)
        if any(
            value is not None and value != key
            for value, key in zip(scope, linked, strict=True)
        ):
            source.issues[f"products.{field}"] = (
                "Quick-look URL reports a different observation, detector or revision."
            )
        obs_id, detnam, version = linked

    so_id = snapshot_so_id(observation) if linked_so_id is None else linked_so_id
    return ProductReference(
        field=field,
        url=url,
        product_type=PRODUCT_TYPES[field],
        access_status="unverified" if url else "missing",
        candidate_id=_native_id(payload.get("id")),
        so_id=so_id,
        source_id=_native_id(payload.get("source_id")),
        obs_id=obs_id,
        detnam=detnam,
        version=version,
        provenance=evidence,
        synthetic=source.context.synthetic,
    )


def bind_product_references(observation: Observation) -> None:
    """Add row-level context and the documented TA JSON link, when supported."""
    products = observation.products
    fields: tuple[ProductField, ...] = (
        "image_url",
        "lc_url",
        "light_curve_url",
        "pdf_url",
        "spectrum_url",
    )
    for field in fields:
        ref = getattr(products, field)
        if ref is not None:
            setattr(products, field, _reference(observation, field, ref.url))
    reported = products.ta_records_url
    original = observation.provenance.payload.get("ta_records_url")
    if (
        reported is None
        and original is not None
        and not (isinstance(original, str) and not original.strip())
    ):
        return
    link = reported.url if reported is not None else products.records
    path = ep_link_path(link)
    if not link:
        return
    json_link = TA_JSON.fullmatch(path) if path else None
    match = json_link
    if match is None and path and reported is None:
        match = TA_PAGE.fullmatch(path)
    if match is None:
        if reported is not None:
            products.ta_records_url = None
            observation.provenance.issues["products.ta_records_url"] = (
                "Expected the documented TDIC TA JSON route."
            )
        return
    so_id = snapshot_so_id(observation)
    if so_id is not None and str(so_id) != match[1]:
        products.ta_records_url = None
        observation.provenance.issues["products.ta_records_url"] = (
            "TA link identifies a different SourceObservation."
        )
        return
    url = link if json_link else TDIC_ORIGIN + TA_JSON_PATH.format(id=match[1])
    products.ta_records_url = _reference(
        observation,
        "ta_records_url",
        url,
        native_field="ta_records_url" if reported is not None else "records",
        derived=json_link is None,
        linked_so_id=match[1] if so_id is None else so_id,
    )


def preview_references(observation: Observation) -> list[ProductReference]:
    """Report both supplied and missing notebook/TA links using only the snapshot."""
    references = []
    for field in PREVIEW_FIELDS:
        value = getattr(observation.products, field)
        references.append(
            value
            if isinstance(value, ProductReference)
            else _reference(observation, field, value)
        )
    return references
