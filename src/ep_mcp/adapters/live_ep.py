"""Authenticated, bounded reads from the pinned TDIC 0.1.0 contract."""

import asyncio
import hashlib
import json
import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Never, Self, TypeVar
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, JsonValue, SecretStr, TypeAdapter, ValidationError

from ep_mcp.adapters.ep import InvalidCandidateID, candidate_by_id
from ep_mcp.adapters.ep_auth import (
    EPCredential,
    InvalidLocalEPSecret,
    contains_ep_token,
)
from ep_mcp.adapters.http import (
    ArchiveHTTP,
    ArchiveHTTPError,
    ArchiveResponse,
    HttpPolicy,
)
from ep_mcp.models import Provenance
from ep_mcp.models.tdic import WXTMeasurement
from ep_mcp.models.archive import Cone, EquatorialPosition
from ep_mcp.models.ep_api import (
    CandidateQuery,
    EPMetadataRead,
    LightCurvePage,
    LightCurveQuery,
    LiveEPAvailability,
    LiveEPErrorKind,
    ObservationVersions,
    ProductManifestQuery,
    ScienceProduct,
    ScienceProductContent,
    ScienceProductPage,
    ScienceProductQuery,
    SOScienceProduct,
)
from ep_mcp.models.observation import (
    Observation,
    ProductReference,
    SourceContext,
    SourceObservation,
)
from ep_mcp.services.coordinates import radius_in, separation_arcsec, transform
from ep_mcp.services.ep_products import TDIC_ORIGIN, preview_references
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize
from ep_mcp.services.product_manifest import (
    PRODUCT_PATH as PRODUCT_PATH,
    PRODUCTS_PATH as PRODUCTS_PATH,
    Page,
    ProductManifestError,
    read_product_manifest,
)

ORIGIN = TDIC_ORIGIN
AUTH_PATH = "/ep/api/check_auth"
CANDIDATES_PATH = "/ep/data_center/api/wxt_source_candidates_by_time"
VERSIONS_PATH = "/ep/api/datacenter/obsevation_data/wxt_observation_detail/"
CONTRACT = "TDIC API 0.1.0"
DECIMAL_ID = re.compile(r"(?:0|[1-9][0-9]{0,159})", re.ASCII)
JSON = TypeAdapter(JsonValue)
R = TypeVar("R", bound=BaseModel)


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


def live_ep_availability(error: LiveEPError) -> LiveEPAvailability:
    if error.kind in ("expired", "revoked"):
        return error.kind
    if error.kind == "authentication":
        return "authentication_failed"
    if error.kind == "forbidden":
        return "denied"
    return "unavailable"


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


def wxt_candidate_request(query: CandidateQuery) -> tuple[dict[str, str], Cone | None]:
    """Translate the bounded UTC query into TDIC's whole-second and degree selectors."""
    params = {"start_time": _utc_second(query.start), "end_time": _utc_second(query.end)}
    if query.cone is None:
        return params, None
    center = query.cone.center
    if center.frame != "FK5_J2000":
        center = transform(center, "FK5_J2000")
    cone = Cone(center=center, radius=radius_in(query.cone, "deg"), unit="deg")
    params.update(ra=str(center.ra_deg), dec=str(center.dec_deg), radius=str(cone.radius))
    return params, cone


@dataclass(frozen=True)
class WXTCandidateBatch:
    observations: tuple[Observation, ...]
    context: SourceContext
    provenance: Provenance
    submitted_cone: Cone | None


class AuthenticatedTDIC:
    """Bounded, connection-local TDIC transport with operation-specific permissions."""

    def __init__(
        self,
        token: SecretStr,
        *,
        permissions: tuple[str, ...],
        denial_message: str,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        synthetic: bool = False,
        expires_at: datetime | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        try:
            self._credential: EPCredential | None = EPCredential(token, expires_at)
        except InvalidLocalEPSecret:
            raise LiveEPError(
                "authentication",
                "Invalid local TDIC credential for EP_TDIC_TOKEN.",
            ) from None
        if synthetic and transport is None:
            raise ValueError("synthetic TDIC mode requires an injected transport")
        self._now = now
        self._identity: int | None = None
        self.granted: frozenset[str] = frozenset()
        self._disabled: Literal["expired", "revoked"] | None = None
        self._auth_lock = asyncio.Lock()
        self._permissions = permissions
        self._denial_message = denial_message
        self._synthetic = synthetic or isinstance(transport, httpx.MockTransport)
        self._policy = policy or HttpPolicy(
            total_seconds=25, max_bytes=8_000_000, retries=1
        )
        self._transport = transport
        self._http: ArchiveHTTP | None = None

    @property
    def synthetic(self) -> bool:
        return self._synthetic

    async def __aenter__(self) -> Self:
        if self._http is not None:
            raise RuntimeError("TDIC provider context is already open")
        self.ensure_active()
        self._http = ArchiveHTTP(
            ORIGIN,
            self._policy,
            transport=self._transport,
            accept_cookies=False,
            trust_env=False,
        )
        return self

    async def __aexit__(self, *args: object) -> None:
        http, self._http = self._http, None
        self._credential = self._identity = None
        if http is not None:
            await http.__aexit__(*args)

    async def _request(
        self,
        path: str,
        params: dict[str, str] | None = None,
        *,
        accept: str = "application/json",
    ) -> ArchiveResponse:
        if self._http is None:
            raise RuntimeError("open the TDIC provider context before use")
        self.ensure_active()
        assert self._credential is not None
        headers = {
            "Accept": accept,
            "tdic-token": self._credential.token.get_secret_value(),
        }
        try:
            response = await self._http.get_response(
                path,
                params,
                headers=headers,
            )
        except ArchiveHTTPError as exc:
            self.ensure_active()
            error = _http_error(exc)
            if self._identity is not None and error.kind == "authentication":
                self._invalidate("revoked")
            raise error from None
        self.ensure_active()
        return response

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
            # TDIC uses the same legacy envelope for auth and request errors.
            await self.revalidate()
            raise LiveEPError(
                "rejected",
                "TDIC rejected the request. Check API eligibility and data permissions.",
            )

        if path != AUTH_PATH:
            assert self._credential is not None
            encoded_body = json.dumps(body, ensure_ascii=False)
            if self._credential.is_present_in(encoded_body):
                raise LiveEPError(
                    "invalid_response", "TDIC returned credential material in data."
                )
        return body, _evidence(path, params, response.body, "JSON")

    def _invalidate(self, kind: Literal["expired", "revoked"]) -> None:
        self.granted = frozenset()
        self._disabled = kind
        self._credential = self._identity = None

    def ensure_active(self) -> None:
        """Fail closed on local expiry or an observed loss of authorization."""
        expiry = self._credential.expires_at if self._credential else None
        if expiry is not None and self._now() >= expiry:
            self._invalidate("expired")
        if self._disabled is not None:
            raise LiveEPError(self._disabled, "TDIC authorization is no longer active.")
        if self._credential is None:
            raise LiveEPError("authentication", "TDIC authorization is unavailable.")

    def restrict_permissions(self, permissions: frozenset[str] | None) -> None:
        """Keep a personal lease within its initially verified grants."""
        if permissions is not None:
            self._permissions = tuple(role for role in self._permissions if role in permissions)

    def pin_account(self, account_id: int | None) -> None:
        """Reject a different TDIC identity when rebuilding a session's providers."""
        if account_id is not None:
            if self._identity is not None and self._identity != account_id:
                self._invalidate("revoked")
                self.ensure_active()
            self._identity = account_id

    @property
    def verified_identity(self) -> int:
        if not self.granted or self._identity is None:
            raise LiveEPError("authentication", "No verified account.")
        return self._identity

    async def revalidate(self) -> None:
        """Verify the same account and the permissions required by this client."""
        async with self._auth_lock:
            self.ensure_active()
            try:
                identity = await self._check_auth()
            except LiveEPError as exc:
                if self._identity is not None and exc.kind in (
                    "authentication",
                    "forbidden",
                ):
                    self._invalidate("revoked")
                self.ensure_active()
                raise
            if self._identity is not None and identity != self._identity:
                self._invalidate("revoked")
                self.ensure_active()
            self._identity = identity

    async def _check_auth(self) -> int:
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
        permissions = user.get("permissions")
        if not isinstance(permissions, list) or not all(
            isinstance(permission, str) for permission in permissions
        ):
            raise LiveEPError(
                "invalid_response", "TDIC returned malformed permission metadata."
            )
        if not any(
            permission in self._permissions for permission in permissions
        ):
            raise LiveEPError("forbidden", self._denial_message)
        self.granted = frozenset(self._permissions).intersection(permissions)
        identity = user["id"]
        assert isinstance(identity, int)
        return identity


class LiveEPProvider(AuthenticatedTDIC):
    """Read authorized WXT candidates with an optional startup snapshot."""

    def __init__(
        self,
        resolver: MetadataResolver,
        query: CandidateQuery | None,
        token: SecretStr,
        *,
        policy: HttpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        synthetic: bool = False,
        measurement_metadata: MeasurementMetadata | None = None,
        expires_at: datetime | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        super().__init__(
            token,
            permissions=("WXT_ACCESS", "TA_TOOLS"),
            denial_message="TDIC denied WXT candidate metadata access.",
            policy=policy,
            transport=transport,
            synthetic=synthetic,
            expires_at=expires_at,
            now=now,
        )
        self._resolver = resolver
        self._measurement_metadata = measurement_metadata
        self._query = query.model_copy(deep=True) if query is not None else None
        self._rows: tuple[Observation, ...] | None = None
        self._details: dict[str, Observation] = {}
        self._context: SourceContext | None = None

    async def __aenter__(self) -> Self:
        await super().__aenter__()
        if self._query is None:
            return self
        try:
            await self.revalidate()
            batch = await self._read_candidates(self._query)
            self._rows, self._context = batch.observations, batch.context
        except BaseException:
            await self.__aexit__()
            raise
        return self

    async def __aexit__(self, *args: object) -> None:
        self._rows = self._context = None
        self._details.clear()
        await super().__aexit__(*args)

    def _invalidate(self, kind: Literal["expired", "revoked"]) -> None:
        super()._invalidate(kind)
        self._details.clear()
        self._rows = self._context = None

    @property
    def context(self) -> SourceContext:
        if self._context is None:
            raise RuntimeError("open the TDIC provider context before use")
        return self._context.model_copy(deep=True)

    def _snapshot(self) -> tuple[Observation, ...]:
        if self._http is not None:
            self.ensure_active()
        if self._rows is None:
            raise RuntimeError("open the TDIC provider context before use")
        return self._rows

    def list_candidates(self) -> Iterator[Observation]:
        return (row.model_copy(deep=True) for row in self._snapshot())

    def get_candidate(self, detection_id: str) -> Observation | None:
        if not DECIMAL_ID.fullmatch(detection_id):
            raise InvalidCandidateID("TDIC lookup requires a decimal candidate ID.")
        row = candidate_by_id(iter(self._snapshot()), detection_id)
        if row is None:
            row = self._details.get(detection_id)
        return row.model_copy(deep=True) if row is not None else None

    @staticmethod
    def detail_measurement(body: dict[str, JsonValue], so_id: int) -> WXTMeasurement:
        """Validate identity before publishing the native document or its projection."""
        row = _validate(WXTMeasurement, body.get("data"), "Malformed WXT detail.")
        if row.so_id != so_id:
            raise LiveEPError("invalid_response", "TDIC returned a different SO ID.")
        return row

    async def resolve_missing(self, detection_id: str) -> None:
        """Resolve an older revision without changing latest-only snapshot enumeration."""
        query = self._query
        if (
            query is None or not DECIMAL_ID.fullmatch(detection_id)
            or not 1 <= int(detection_id) <= 2147483647
            or self.get_candidate(detection_id) is not None
        ):
            return
        body, evidence = await self.source_observation_detail(int(detection_id))
        data = body["data"]
        assert isinstance(data, dict)
        context = self.context.model_copy(update={
            "origin": evidence.source_url, "retrieved_at": evidence.retrieved_at,
            "instrument": "WXT", "serializer": "TDICSourceObservation",
        })
        evidence.field_locator = "/data"
        obs = normalize(SourceObservation.model_validate(data), context, self._resolver,
                        api=evidence)
        if obs.timing.obs_time is None or obs.provenance.quarantined:
            raise LiveEPError("invalid_response", "Invalid WXT detail astrometry or time.")
        if not query.start < obs.timing.obs_time < query.end:
            return
        if query.cone is not None:
            loc = obs.localization
            if loc.ra is None or loc.dec is None:
                return
            point = EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000")
            if separation_arcsec(query.cone.center, point) > radius_in(query.cone, "arcsec"):
                return
        if len(self._details) >= 128:
            self._details.pop(next(iter(self._details)))
        self._details[detection_id] = obs

    async def search_candidates(self, query: CandidateQuery) -> WXTCandidateBatch:
        """Run a per-call TDIC query without replacing the connection's snapshot."""
        await self.revalidate()
        return await self._read_candidates(query)

    async def _read_candidates(self, query: CandidateQuery) -> WXTCandidateBatch:
        params, cone = wxt_candidate_request(query)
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
            rows.append(self._normalize(native, context, evidence, index, query))
        return WXTCandidateBatch(tuple(rows), context, evidence, cone)

    def _normalize(
        self,
        native: SourceObservation,
        context: SourceContext,
        evidence: Provenance,
        index: int,
        query: CandidateQuery,
    ) -> Observation:
        valid_id = type(native.id) is int and DECIMAL_ID.fullmatch(str(native.id))
        obs = normalize(
            native,
            context,
            self._resolver,
            self._measurement_metadata,
            api=evidence.model_copy(
                update={
                    "record_id": str(native.id) if valid_id else f"row-{index}",
                    "field_locator": f"/{index}",
                }
            ),
        )
        if not valid_id:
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
            and not query.start < obs.timing.obs_time < query.end
        ):
            obs.provenance.issues["timing.obs_time"] = (
                "Observation start falls outside the requested TDIC open interval."
            )
            obs.provenance.quarantined = True
        return obs

    async def source_observation_detail(self, so_id: int) -> tuple[dict[str, JsonValue], Provenance]:
        """Read the authorized SO document, whose success schema is unspecified."""
        await self.revalidate()
        body, evidence = await self._read(f"/ep/api/datacenter/source_observation/{so_id}")
        if not isinstance(body, dict):
            raise LiveEPError("invalid_response", "Expected a TDIC source observation object.")
        self.detail_measurement(body, so_id)
        evidence.record_id = str(so_id)
        return body, evidence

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
        selector = ProductManifestQuery.model_validate(
            query.model_dump() | {"level": 3}, strict=True
        )
        try:
            return await read_product_manifest(selector, self._read, page_model)
        except ProductManifestError as exc:
            raise LiveEPError("invalid_response", str(exc)) from None

    def list_so_product_references(self, detection_id: str) -> list[ProductReference]:
        """Return URL metadata from the snapshot, including missing references."""
        return preview_references(self._require_so(detection_id))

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
        self.ensure_active()
        assert self._credential is not None
        token = self._credential.token.get_secret_value()
        if (
            not re.fullmatch(r"[A-Za-z0-9._~-]{1,2048}", product_id)
            or product_id in (".", "..")
            or contains_ep_token(product_id, token)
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


def _record_failure(record: SOScienceProduct, error: LiveEPError) -> None:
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
            "TDIC did not authorize the request.",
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
