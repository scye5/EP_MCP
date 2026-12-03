"""Authenticated, bounded reads from the pinned TDIC 0.1.0 contract."""

import hashlib
import json
import math
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Literal, Never, Self, TypeVar
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, JsonValue, SecretStr, TypeAdapter, ValidationError

from ep_mcp.adapters.ep import InvalidCandidateID, candidate_by_id
from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.models import Provenance
from ep_mcp.models.ep_api import (
    CandidateQuery,
    EPMetadataRead,
    LightCurvePage,
    LightCurveQuery,
    ObservationVersions,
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
CONTRACT = "TDIC API 0.1.0"
SO_ID = re.compile(r"(?:0|[1-9][0-9]{0,159})", re.ASCII)
JSON = TypeAdapter(JsonValue)
R = TypeVar("R", bound=BaseModel)


class LiveEPError(RuntimeError):
    """Safe diagnostic independent of upstream bodies, headers and account data."""

    def __init__(
        self,
        kind: Literal[
            "authentication",
            "forbidden",
            "rejected",
            "not_found",
            "stale",
            "rate_limit",
            "timeout",
            "network",
            "oversize",
            "http",
            "invalid_response",
        ],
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
        if not SO_ID.fullmatch(detection_id):
            raise InvalidCandidateID(
                "TDIC candidate IDs must be decimal SO identifiers."
            )
        row = candidate_by_id(iter(self._snapshot()), detection_id)
        return row.model_copy(deep=True) if row is not None else None

    async def _read(
        self,
        path: str,
        params: dict[str, str] | None = None,
    ) -> tuple[JsonValue, Provenance]:
        if self._http is None:
            raise RuntimeError("open the TDIC provider context before use")
        try:
            response = await self._http.get(
                path,
                params,
                headers={
                    "Accept": "application/json",
                    "tdic-token": self._token.get_secret_value(),
                },
            )
        except ArchiveHTTPError as exc:
            raise _http_error(exc) from None
        try:
            body = JSON.validate_python(
                json.loads(
                    response, parse_constant=_reject_constant, parse_float=_finite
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
            raise LiveEPError(
                "rejected",
                "TDIC rejected the request. Check API eligibility and data permissions.",
            )

        url = ORIGIN + path
        request = "GET " + url + ("?" + urlencode(params) if params else "")
        digest = hashlib.sha256(response).hexdigest()
        evidence = Provenance(
            evidence_id="sha256:" + digest,
            provider="EP TDIC",
            record_id=path,
            source_url=url,
            retrieved_at=datetime.now(UTC),
            field_locator="/",
            extraction_method=f"{CONTRACT} JSON",
            request_sha256=hashlib.sha256(request.encode()).hexdigest(),
            response_sha256=digest,
        )
        return body, evidence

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
        if type(native.id) is not int or not SO_ID.fullmatch(str(native.id)):
            obs.identity.id = None
            obs.provenance.issues["identity.id"] = (
                "TDIC did not supply a valid integer SO ID."
            )
            obs.provenance.quarantined = True
        if native.source_id is not None and (
            type(native.source_id) is not int
            or not SO_ID.fullmatch(str(native.source_id))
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
            LightCurvePage, body, "TDIC returned a malformed light-curve inventory."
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
        return EPMetadataRead[LightCurvePage](metadata=metadata, provenance=evidence)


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
