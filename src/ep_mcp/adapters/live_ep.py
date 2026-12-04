"""Authenticated, bounded reads from the pinned TDIC 0.1.0 contract."""

import hashlib
import json
import math
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Literal, Never, Self, TypeVar
from urllib.parse import quote, urlencode

import httpx
from pydantic import BaseModel, JsonValue, SecretStr, TypeAdapter, ValidationError

from ep_mcp.adapters.ep import InvalidCandidateID, candidate_by_id
from ep_mcp.adapters.http import (
    ArchiveHTTP,
    ArchiveHTTPError,
    ArchiveResponse,
    HttpPolicy,
)
from ep_mcp.models import Provenance
from ep_mcp.models.ep_api import (
    CandidateQuery,
    EPMetadataRead,
    LightCurvePage,
    LightCurveQuery,
    LiveEPErrorKind,
    ObservationVersions,
    ProductPage,
    QuickLookContent,
    QuickLookField,
    ScienceProduct,
    ScienceProductContent,
    ScienceProductPage,
    ScienceProductQuery,
    SOProductReference,
    SOReferenceField,
    SOReferenceRole,
    SOScienceProduct,
)
from ep_mcp.models.observation import Observation, SourceContext, SourceObservation
from ep_mcp.services.coordinates import radius_in, transform
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize

ORIGIN = "https://ep.bao.ac.cn"
AUTH_PATH = "/ep/api/check_auth"
CANDIDATES_PATH = "/ep/data_center/api/wxt_source_candidates_by_time"
VERSIONS_PATH = "/ep/api/datacenter/obsevation_data/wxt_observation_detail/"
PRODUCTS_PATH = "/ep/api/science/observations/{instrument}/{obs_id}/products"
PRODUCT_PATH = "/ep/api/science/products/{product_id}"
CONTRACT = "TDIC API 0.1.0"
DECIMAL_ID = re.compile(r"(?:0|[1-9][0-9]{0,159})", re.ASCII)
JSON = TypeAdapter(JsonValue)
R = TypeVar("R", bound=BaseModel)
Page = TypeVar("Page", bound=ProductPage[ScienceProduct] | LightCurvePage)
SO_REFERENCES: dict[SOReferenceField, SOReferenceRole] = {
    "url": "so_page",
    "image_url": "image_preview",
    "light_curve_url": "light_curve_quicklook",
    "spectrum_url": "spectrum_quicklook",
    "records": "review_history",
}
QUICK_LOOK_ROUTES: dict[QuickLookField, str] = {
    "image_url": "image",
    "light_curve_url": "lc",
    "spectrum_url": "spectrum",
}
QUICK_LOOK_PATH = "/ep/data_center/obsevation_data/quick_look/"


class LiveEPError(RuntimeError):
    """Safe diagnostic independent of upstream bodies, headers and account data."""

    def __init__(
        self,
        kind: LiveEPErrorKind,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,
    ):
        super().__init__(message)
        self.kind, self.status, self.retryable = kind, status, retryable


def _reject_constant(value: str) -> Never:
    raise ValueError("invalid JSON number")


def _finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        _reject_constant(value)
    return number


def _utc_second(value: datetime) -> str:
    return value.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="seconds")


def _validate(model: type[R], body: JsonValue, message: str) -> R:
    try:
        return model.model_validate(body, strict=True)
    except ValidationError:
        raise LiveEPError("invalid_response", message) from None


class LiveEPProvider:
    """Acquire a single immutable candidate snapshot on entering the async context.

    Candidate list and by-ID lookup then implement the synchronous EPProvider
    interface. Additional metadata operations use the same authenticated client.
    """

    def __init__(
        self,
        resolver: MetadataResolver,
        query: CandidateQuery,
        token: SecretStr,
        *,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        synthetic: bool = False,
    ):
        secret = token.get_secret_value()
        if (
            not 0 < len(secret) <= 8192
            or not secret.isascii()
            or not all("!" <= c <= "~" for c in secret)
        ):
            raise LiveEPError(
                "authentication",
                "Provide a valid pre-issued TDIC token in EP_TDIC_TOKEN.",
            )
        if synthetic and transport is None:
            raise ValueError("synthetic TDIC mode requires an injected transport")
        self._token = token
        self._resolver = resolver
        self._query = query.model_copy(deep=True)
        self._synthetic = synthetic or isinstance(transport, httpx.MockTransport)
        self._policy = policy or HttpPolicy(
            total_seconds=25, max_bytes=8_000_000, retries=1
        )
        self._transport = transport
        self._http: ArchiveHTTP | None = None
        self._rows: tuple[Observation, ...] | None = None
        self._context: SourceContext | None = None

    async def __aenter__(self) -> Self:
        if self._http is not None:
            raise RuntimeError("TDIC provider context is already open")
        self._http = ArchiveHTTP(
            ORIGIN,
            self._policy,
            transport=self._transport,
            accept_cookies=False,
        )
        try:
            await self._check_auth()
            await self._load_candidates()
        except BaseException:
            await self.__aexit__()
            raise
        return self

    async def __aexit__(self, *args: object) -> None:
        http, self._http = self._http, None
        self._rows = self._context = None
        if http is not None:
            await http.__aexit__(*args)

    @property
    def context(self) -> SourceContext:
        if self._context is None:
            raise RuntimeError("open the TDIC provider context before use")
        return self._context.model_copy(deep=True)

    def _snapshot(self) -> tuple[Observation, ...]:
        if self._rows is None:
            raise RuntimeError("open the TDIC provider context before use")
        return self._rows

    def list_candidates(self) -> Iterator[Observation]:
        return (row.model_copy(deep=True) for row in self._snapshot())

    def get_candidate(self, detection_id: str) -> Observation | None:
        if not DECIMAL_ID.fullmatch(detection_id):
            raise InvalidCandidateID("TDIC lookup requires a decimal candidate ID.")
        row = candidate_by_id(iter(self._snapshot()), detection_id)
        return row.model_copy(deep=True) if row is not None else None

    async def _request(
        self,
        path: str,
        params: dict[str, str] | None = None,
        *,
        accept: str = "application/json",
        authenticated: bool = True,
    ) -> ArchiveResponse:
        if self._http is None:
            raise RuntimeError("open the TDIC provider context before use")
        headers = {"Accept": accept}
        if authenticated:
            headers["tdic-token"] = self._token.get_secret_value()
        try:
            return await self._http.get_response(
                path,
                params,
                headers=headers,
            )
        except ArchiveHTTPError as exc:
            raise _http_error(exc) from None

    async def _read(
        self,
        path: str,
        params: dict[str, str] | None = None,
    ) -> tuple[JsonValue, Provenance]:
        response = await self._request(path, params)
        try:
            if response.status != 200:
                raise ValueError("unexpected successful response status")
            body = JSON.validate_python(
                json.loads(
                    response.body, parse_constant=_reject_constant, parse_float=_finite
                ),
                strict=True,
            )
        except (ValueError, RecursionError):
            raise LiveEPError(
                "invalid_response", "TDIC returned an invalid JSON response."
            ) from None
        if isinstance(body, dict) and (
            "error" in body or body.get("status") in ("error", "denied")
        ):
            if path == AUTH_PATH:
                raise LiveEPError(
                    "authentication", "TDIC rejected the token or API eligibility."
                )
            if path == CANDIDATES_PATH:
                # TDIC uses the same legacy envelope for auth and query errors.
                await self._check_auth()
            raise LiveEPError(
                "rejected",
                "TDIC rejected the request. Check API eligibility and data permissions.",
            )

        if path != AUTH_PATH:
            token = self._token.get_secret_value()
            encoded_body = json.dumps(body, ensure_ascii=False)
            literal = json.dumps(token)
            if (
                literal in encoded_body
                or len(token) >= 16
                and any(
                    value in encoded_body
                    for value in (literal[1:-1], quote(token, safe=""))
                )
            ):
                raise LiveEPError(
                    "invalid_response", "TDIC returned credential material in data."
                )
        return body, _evidence(path, params, response.body, "JSON")

    async def _check_auth(self) -> None:
        body, _ = await self._read(AUTH_PATH)
        if not isinstance(body, dict) or type(body.get("authenticated")) is not bool:
            raise LiveEPError(
                "invalid_response", "TDIC returned malformed authentication metadata."
            )
        if body.get("authenticated") is False:
            raise LiveEPError(
                "authentication", "TDIC did not authenticate the supplied token."
            )
        user = body.get("user")
        if not isinstance(user, dict) or type(user.get("id")) is not int:
            raise LiveEPError(
                "invalid_response",
                "TDIC did not return a valid authenticated identity.",
            )

    async def _load_candidates(self) -> None:
        query = self._query
        params = {
            "start_time": _utc_second(query.start),
            "end_time": _utc_second(query.end),
        }
        if query.cone is not None:
            position = query.cone.center
            if position.frame != "FK5_J2000":
                position = transform(position, "FK5_J2000")
            params.update(
                ra=str(position.ra_deg),
                dec=str(position.dec_deg),
                radius=str(radius_in(query.cone, "deg")),
            )
        body, evidence = await self._read(CANDIDATES_PATH, params)
        if not isinstance(body, list):
            raise LiveEPError(
                "invalid_response", "TDIC candidate response must be an array."
            )
        if len(body) > 10_000:
            raise LiveEPError(
                "oversize",
                "TDIC returned too many candidates. Use a shorter window or a cone.",
            )
        context = SourceContext(
            origin=f"{CONTRACT} {CANDIDATES_PATH}",
            release="unreported",
            serializer="NotebookQuickToolSO",
            retrieved_at=evidence.retrieved_at,
            synthetic=self._synthetic,
        )
        evidence.source_url = ORIGIN + CANDIDATES_PATH + "?" + urlencode(params)
        rows = []
        for index, value in enumerate(body):
            if not isinstance(value, dict):
                raise LiveEPError(
                    "invalid_response",
                    "TDIC candidate array contains a non-object row.",
                )
            native = _validate(
                SourceObservation, value, "Malformed TDIC candidate row."
            )
            rows.append(self._normalize(native, context, evidence, index))
        self._rows, self._context = tuple(rows), context

    def _normalize(
        self,
        native: SourceObservation,
        context: SourceContext,
        evidence: Provenance,
        index: int,
    ) -> Observation:
        obs = normalize(native, context, self._resolver)
        if type(native.id) is not int or not DECIMAL_ID.fullmatch(str(native.id)):
            obs.identity.id = None
            obs.provenance.issues["identity.id"] = (
                "TDIC did not supply a valid integer candidate ID."
            )
            obs.provenance.quarantined = True
        if native.source_id is not None and (
            type(native.source_id) is not int
            or not DECIMAL_ID.fullmatch(str(native.source_id))
        ):
            obs.identity.source_id = None
            obs.provenance.issues["identity.source_id"] = (
                "TDIC did not supply an integer Source ID."
            )
        if native.obs_id is not None and (
            not isinstance(native.obs_id, str) or not native.obs_id.strip()
        ):
            obs.identity.obs_id = None
            obs.provenance.issues["identity.obs_id"] = (
                "TDIC observation ID must be a nonempty string."
            )
        if (
            obs.timing.obs_time is not None
            and not self._query.start < obs.timing.obs_time < self._query.end
        ):
            obs.provenance.issues["timing.obs_time"] = (
                "Observation start falls outside the requested TDIC open interval."
            )
            obs.provenance.quarantined = True
        obs.provenance.api = evidence.model_copy(
            update={
                "record_id": obs.identity.id or f"row-{index}",
                "field_locator": f"/{index}",
                "revision": obs.pipeline.version,
            }
        )
        return obs

    async def get_observation_versions(
        self,
        obs_id: str,
        detnam: str,
    ) -> EPMetadataRead[ObservationVersions] | None:
        """Read WXT observation version navigation for a key in the snapshot."""
        if not re.fullmatch(r"[0-9]{1,32}", obs_id) or not re.fullmatch(
            r"(?:CMOS)?[0-9]{1,2}", detnam
        ):
            raise ValueError(
                "Expected a numeric observation ID and CMOS detector name or number."
            )
        if not any(
            row.identity.obs_id == obs_id
            and row.pipeline.detnam is not None
            and row.pipeline.detnam.removeprefix("CMOS").lstrip("0")
            == detnam.removeprefix("CMOS").lstrip("0")
            and (
                row.pipeline.instrument is None
                or row.pipeline.instrument.upper() == "WXT"
            )
            for row in self._snapshot()
        ):
            raise ValueError(
                "Select a WXT observation and detector from the current candidate snapshot."
            )
        try:
            body, evidence = await self._read(
                VERSIONS_PATH, {"obs_id": obs_id, "detnam": detnam}
            )
        except LiveEPError as exc:
            if exc.kind == "not_found":
                return None
            raise
        metadata = _validate(
            ObservationVersions, body, "TDIC observation version metadata is malformed."
        )
        evidence.record_id = obs_id
        return EPMetadataRead[ObservationVersions](
            metadata=metadata, provenance=evidence
        )

    async def list_light_curve_products(
        self,
        query: LightCurveQuery,
    ) -> EPMetadataRead[LightCurvePage]:
        """Read one page of level-3 light-curve metadata. Product URLs are references."""
        return await self._list_product_page(query, LightCurvePage)

    async def list_science_products(
        self, query: ScienceProductQuery
    ) -> EPMetadataRead[ScienceProductPage]:
        """Read a level-3 inventory page for an exact processed-product selector."""
        return await self._list_product_page(query, ScienceProductPage)

    async def _list_product_page(
        self, query: ScienceProductQuery, page_model: type[Page]
    ) -> EPMetadataRead[Page]:
        path = PRODUCTS_PATH.format(instrument=query.instrument, obs_id=query.obs_id)
        params = {
            "level": "3",
            "detnam": query.detnam,
            "version": query.version,
            "product_type": query.product_type,
            "page_size": str(query.page_size),
        }
        if query.cursor is not None:
            params["cursor"] = query.cursor
        body, evidence = await self._read(path, params)
        metadata = _validate(
            page_model, body, "TDIC returned a malformed science-product inventory."
        )
        if (
            len(metadata.items) > query.page_size
            or metadata.page.next_cursor is not None
            and metadata.page.next_cursor == query.cursor
            or any(
                (row.instrument, row.obs_id, row.detnam, row.version, row.product_type)
                != (
                    query.instrument,
                    query.obs_id,
                    query.detnam,
                    query.version,
                    query.product_type,
                )
                for row in metadata.items
            )
        ):
            raise LiveEPError(
                "invalid_response",
                "TDIC inventory does not match the requested selector or continuation.",
            )
        evidence.record_id = query.obs_id
        evidence.revision = query.version
        return EPMetadataRead(metadata=metadata, provenance=evidence)

    def list_so_product_references(self, detection_id: str) -> list[SOProductReference]:
        """Describe the five notebook fields locally, including missing references."""
        obs = self._require_so(detection_id)
        return [
            self._so_reference(obs, field, role)
            for field, role in SO_REFERENCES.items()
        ]

    def _so_reference(
        self, obs: Observation, field: SOReferenceField, role: SOReferenceRole
    ) -> SOProductReference:
        evidence = obs.provenance.api
        assert evidence is not None and obs.identity.id is not None
        value = getattr(obs.products, field)
        url = value.url if field in QUICK_LOOK_ROUTES and value else value
        return SOProductReference(
            field=field,
            product_type=role,
            so_id=obs.identity.so_id or obs.identity.id,
            obs_id=obs.identity.obs_id,
            revision=obs.pipeline.version,
            source_url=url,
            retrieval_status="reference_only" if url else "missing",
            provenance=evidence.model_copy(
                update={"field_locator": f"{evidence.field_locator}/{field}"}
            ),
            synthetic=self._synthetic,
        )

    async def get_quicklook_content(
        self, detection_id: str, field: QuickLookField
    ) -> QuickLookContent:
        """Retrieve a verified GIF preview route without forwarding TDIC credentials."""
        if field not in QUICK_LOOK_ROUTES:
            raise ValueError(
                "Select an image, light-curve or spectrum quick-look field."
            )
        obs = self._require_so(detection_id)
        record = self._so_reference(obs, field, SO_REFERENCES[field])
        if record.source_url is None:
            return QuickLookContent(record)
        path = _quicklook_path(obs, field, record.source_url)
        if path is None:
            record.retrieval_status = "unsupported_reference"
            return QuickLookContent(record)
        try:
            response = await self._request(
                path, accept="image/gif", authenticated=False
            )
            data = response.body
            width = int.from_bytes(data[6:8], "little")
            height = int.from_bytes(data[8:10], "little")
            if (
                response.status != 200
                or response.content_type != "image/gif"
                or len(data) <= 13
                or not data.startswith((b"GIF87a", b"GIF89a"))
                or not data.endswith(b"\x3b")
                or not width
                or not height
            ):
                raise LiveEPError(
                    "invalid_response",
                    "TDIC did not return a GIF quick-look preview.",
                    status=response.status,
                )
        except LiveEPError as exc:
            _record_failure(record, exc)
            return QuickLookContent(record)
        evidence = _evidence(path, None, data, "quick-look GIF")
        evidence.record_id = record.so_id
        evidence.revision = record.revision
        record.retrieval_status = "retrieved"
        record.content_type = "image/gif"
        record.file_format = "GIF"
        record.width_px = width
        record.height_px = height
        record.content_provenance = evidence
        record.http_status = response.status
        return QuickLookContent(record, data)

    def _require_so(self, detection_id: str) -> Observation:
        obs = self.get_candidate(detection_id)
        if obs is None:
            raise ValueError("Select an SO from the current candidate snapshot.")
        return obs

    async def get_science_product_metadata(
        self, detection_id: str, product_id: str
    ) -> SOScienceProduct:
        """Resolve one inventory-issued ID and verify its WXT scope against the SO."""
        obs = self._require_so(detection_id)
        detector = obs.pipeline.detnam or ""
        if (
            obs.provenance.quarantined
            or not re.fullmatch(r"[0-9]{11}", obs.identity.obs_id or "")
            or not re.fullmatch(r"CMOS[0-9]{1,2}", detector)
            or not obs.pipeline.version
            or (obs.pipeline.instrument or "WXT").upper() != "WXT"
        ):
            raise ValueError(
                "Select a usable WXT SO with observation, CMOS and revision metadata."
            )
        token = self._token.get_secret_value()
        if (
            not re.fullmatch(r"[A-Za-z0-9._~-]{1,2048}", product_id)
            or product_id in (".", "..")
            or product_id == token
            or len(token) >= 16
            and token in product_id
        ):
            raise ValueError(
                "Use an opaque science-product ID from the TDIC inventory."
            )
        path = PRODUCT_PATH.format(product_id=product_id)
        body, evidence = await self._read(path)
        product = _validate(
            ScienceProduct, body, "TDIC returned malformed product metadata."
        )
        content_path = path + "/content"
        if (
            product.product_id != product_id
            or product.content_url not in (content_path, ORIGIN + content_path)
            or (product.instrument, product.obs_id, product.detnam, product.version)
            != (
                "WXT",
                obs.identity.obs_id,
                f"CMOS{int(detector[4:]):02d}",
                obs.pipeline.version,
            )
            or product.checksum is not None
            and not re.fullmatch(r"[A-Fa-f0-9]{32}", product.checksum)
        ):
            raise LiveEPError(
                "invalid_response",
                "TDIC product metadata conflicts with the controlled URL, checksum or SO scope.",
            )
        so_id = obs.identity.so_id or detection_id
        evidence.record_id = so_id
        evidence.revision = product.archive_version
        return SOScienceProduct(
            so_id=so_id,
            obs_id=product.obs_id,
            product_type=product.product_type,
            source_url=ORIGIN + content_path,
            retrieval_status="metadata_available",
            metadata=product,
            provenance=evidence,
            synthetic=self._synthetic,
        )

    async def get_science_product_content(
        self, detection_id: str, product_id: str
    ) -> ScienceProductContent:
        """Read a bounded level-3 file after rechecking its archive metadata and scope."""
        record = await self.get_science_product_metadata(detection_id, product_id)
        path = PRODUCT_PATH.format(product_id=product_id) + "/content"
        try:
            size = record.metadata.size_bytes
            if size is not None and size > self._policy.max_bytes:
                raise LiveEPError(
                    "oversize", "TDIC product exceeds the response budget."
                )
            response = await self._request(
                path, accept="application/fits, image/png, application/octet-stream"
            )
            file_format = _product_format(response)
            checksum = record.metadata.checksum
            advertised_type = (
                record.metadata.mime_type.partition(";")[0].strip().lower()
            )
            if (
                file_format is None
                or advertised_type in ("application/fits", "image/png")
                and file_format
                != {"application/fits": "FITS", "image/png": "PNG"}[advertised_type]
                or size is not None
                and size != len(response.body)
                or checksum is not None
                and hashlib.md5(response.body, usedforsecurity=False).hexdigest()
                != checksum.lower()
            ):
                raise LiveEPError(
                    "invalid_response",
                    "TDIC content did not match the file contract or archive metadata.",
                    status=response.status,
                )
        except LiveEPError as exc:
            _record_failure(record, exc)
            return ScienceProductContent(record=record)
        evidence = _evidence(path, None, response.body, "controlled file")
        evidence.record_id = record.so_id
        evidence.revision = record.metadata.archive_version
        record.retrieval_status = "retrieved"
        record.content_type = response.content_type
        record.file_format = file_format
        record.content_provenance = evidence
        record.http_status = response.status
        return ScienceProductContent(record=record, data=response.body)


def _quicklook_path(obs: Observation, field: QuickLookField, url: str) -> str | None:
    path = url.removeprefix(ORIGIN)
    index = r"(?P<index>[0-9]{1,10})/" if field != "image_url" else ""
    match = re.fullmatch(
        QUICK_LOOK_PATH + QUICK_LOOK_ROUTES[field] + r"/(?P<obs_id>[0-9]{11})/"
        r"(?P<detnam>CMOS[0-9]{1,2})/" + index + r"(?P<version>[A-Za-z0-9_-]{1,16})",
        path,
    )
    if (
        match is None
        or obs.provenance.quarantined
        or (obs.pipeline.instrument or "WXT").upper() != "WXT"
        or (match["obs_id"], match["detnam"], match["version"])
        != (obs.identity.obs_id, obs.pipeline.detnam, obs.pipeline.version)
        or (
            field != "image_url"
            and obs.identity.index_in_det is not None
            and int(match["index"]) != obs.identity.index_in_det
        )
    ):
        return None
    return path


def _record_failure(
    record: SOProductReference | SOScienceProduct, error: LiveEPError
) -> None:
    record.retrieval_status = "unavailable"
    record.failure = error.kind
    record.http_status = error.status
    record.retryable = error.retryable


def _evidence(
    path: str, params: dict[str, str] | None, response: bytes, extraction: str
) -> Provenance:
    url = ORIGIN + path
    request = "GET " + url + ("?" + urlencode(params) if params else "")
    digest = hashlib.sha256(response).hexdigest()
    return Provenance(
        evidence_id="sha256:" + digest,
        provider="EP TDIC",
        record_id=path,
        source_url=url,
        retrieved_at=datetime.now(UTC),
        field_locator="/",
        extraction_method=f"{CONTRACT} {extraction}",
        request_sha256=hashlib.sha256(request.encode()).hexdigest(),
        response_sha256=digest,
    )


def _product_format(response: ArchiveResponse) -> Literal["FITS", "PNG"] | None:
    if response.status != 200:
        return None
    if response.content_type in ("application/fits", "application/octet-stream"):
        if response.body.startswith(b"SIMPLE  = ") and len(response.body) % 2880 == 0:
            return "FITS"
    if response.content_type in ("image/png", "application/octet-stream"):
        if response.body.startswith(b"\x89PNG\r\n\x1a\n"):
            return "PNG"
    return None


def _http_error(error: ArchiveHTTPError) -> LiveEPError:
    status = error.status
    if status in (301, 302, 303, 307, 308, 401):
        return LiveEPError(
            "authentication",
            "TDIC requires a valid token. Replace it and reconnect.",
            status=status,
        )
    if status == 403:
        return LiveEPError(
            "forbidden", "TDIC denied API or data access.", status=status
        )
    if status == 404:
        return LiveEPError(
            "not_found", "TDIC returned not found or not accessible.", status=status
        )
    if status == 409:
        return LiveEPError(
            "stale",
            "TDIC archive selection changed. Restart from the first page.",
            status=status,
        )
    if status == 429 or error.kind == "rate_limit":
        return LiveEPError(
            "rate_limit",
            "TDIC rate limit exceeded the request budget.",
            status=status,
            retryable=True,
        )
    if status == 413 or error.kind == "oversize":
        return LiveEPError(
            "oversize",
            "TDIC response exceeded the request budget. Narrow the query.",
            status=status,
        )
    if error.kind in ("timeout", "network"):
        return LiveEPError(
            error.kind,
            f"TDIC request failed ({error.kind}).",
            status=status,
            retryable=True,
        )
    return LiveEPError(
        "http", "TDIC read request failed.", status=status, retryable=error.retryable
    )
