"""Documented FXT and WXT observation read operations and local replay."""

from importlib.resources import files
from pathlib import Path
from typing import Protocol, Self

import httpx
from pydantic import AwareDatetime, Field

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.adapters.live_ep import (
    ORIGIN,
    VERSIONS_PATH,
    AuthenticatedTDIC,
    LiveEPError,
    _evidence,
    _validate,
)
from ep_mcp.models import Record
from ep_mcp.models.ep_api import ObservationVersions
from ep_mcp.models.ep_observations import (
    FXTNotebookResponse,
    FXTSearchQuery,
    FXTSearchResult,
    ObservationDetailQuery,
    ObservationDetailResult,
    ObservationMode,
    ObservationStatus,
)
from ep_mcp.services.ep_observations import fxt_notebook_request, project_fxt_notebook
from ep_mcp.services.ep_products import ep_link_path


class FXTObservationProvider(Protocol):
    async def search(self, query: FXTSearchQuery) -> FXTSearchResult: ...


class WXTNavigationProvider(Protocol):
    @property
    def source(self) -> ObservationMode: ...

    @property
    def synthetic(self) -> bool: ...

    async def navigation(
        self, query: ObservationDetailQuery
    ) -> ObservationDetailResult: ...


class LiveFXTObservationProvider(AuthenticatedTDIC):
    """Use FXT-specific role checks, independently of WXT candidate access."""

    def __init__(
        self,
        credential: EPCredential,
        *,
        policy: HttpPolicy,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        super().__init__(
            credential.token,
            permissions=("FXT_ACCESS", "FXT_VIEW"),
            denial_message="TDIC requires FXT_ACCESS or FXT_VIEW for this search.",
            policy=policy,
            transport=transport,
            expires_at=credential.expires_at,
        )
        self.pin_account(credential.account_id)
        self.restrict_permissions(credential.binding_permissions)

    @property
    def synthetic(self) -> bool:
        return self._synthetic

    async def search(self, query: FXTSearchQuery) -> FXTSearchResult:
        request = fxt_notebook_request(query)
        await self.revalidate()
        body, evidence = await self._read(request.path, request.parameters)
        response = _validate(
            FXTNotebookResponse, body, "TDIC returned invalid FXT search metadata."
        )
        try:
            observations = project_fxt_notebook(query, response, limit=request.limit)
        except ValueError:
            raise LiveEPError(
                "invalid_response", "TDIC returned conflicting FXT search metadata."
            ) from None
        return FXTSearchResult(
            query=query,
            branch=query.branch,
            source="live",
            access_scope="authorized",
            synthetic=self._synthetic,
            status="ok",
            upstream_status=200,
            submitted_position=request.position,
            submitted_radius_arcsec=request.radius_arcsec,
            observations=observations,
            provenance=evidence,
        )


def _navigation_projection(value: ObservationVersions) -> ObservationVersions:
    if str(value.latest_version) not in value.all_versions:
        raise ValueError("The latest TDIC version is missing from the navigation map.")
    for link in value.all_versions.values():
        if (
            len(link) > 2048
            or any(char.isspace() or not char.isprintable() for char in link)
            or "\\" in link
            or not ep_link_path(link.split("?", 1)[0].split("#", 1)[0])
        ):
            raise ValueError("Expected same-origin TDIC version-navigation links.")
    return ObservationVersions(
        latest_version=value.latest_version,
        all_versions=value.all_versions,
    )


class LiveWXTNavigationProvider:
    source: ObservationMode = "live"

    def __init__(
        self,
        *,
        policy: HttpPolicy,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.synthetic = isinstance(transport, httpx.MockTransport)
        self._http = ArchiveHTTP(
            ORIGIN,
            policy,
            transport=transport,
            accept_cookies=False,
            trust_env=False,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._http.__aexit__(*args)

    async def navigation(
        self, query: ObservationDetailQuery
    ) -> ObservationDetailResult:
        assert query.obs_id is not None and query.detnam is not None and query.instrument == "WXT"
        params = {"obs_id": query.obs_id, "detnam": query.detnam}
        result = ObservationDetailResult(
            query=query,
            source=self.source,
            synthetic=self.synthetic,
            status="ok",
            navigation_access_scope="release_unverified",
        )
        try:
            try:
                response = await self._http.get_response(
                    VERSIONS_PATH, params, headers={"Accept": "application/json"}
                )
            except ArchiveHTTPError as first:
                if first.status != 404 or len(query.obs_id) != 10:
                    raise
                params["obs_id"] = "0" + query.obs_id
                response = await self._http.get_response(
                    VERSIONS_PATH, params, headers={"Accept": "application/json"}
                )
        except ArchiveHTTPError as exc:
            result.upstream_status = exc.status
            if exc.status == 404:
                result.status = "not_found"
                result.detail = "TDIC returned no WXT version navigation for this ObsID and detector."
            elif exc.status in (401, 403):
                result.status = "access_denied"
                result.detail = "TDIC denied WXT version navigation."
            else:
                result.status = "unavailable"
                result.detail = "TDIC WXT version navigation could not be retrieved."
            return result
        result.upstream_status = response.status
        try:
            if response.status != 200 or response.content_type != "application/json":
                raise ValueError("Expected WXT version navigation JSON.")
            result.navigation = _navigation_projection(
                ObservationVersions.model_validate_json(response.body, strict=True)
            )
        except ValueError:
            result.status = "invalid_response"
            result.detail = "TDIC returned invalid WXT version navigation."
            return result
        evidence = _evidence(
            VERSIONS_PATH, params, response.body, "WXT version navigation JSON"
        )
        evidence.record_id = params["obs_id"]
        result.provenance = evidence
        return result


class FXTCapture(Record):
    query: FXTSearchQuery
    response: FXTNotebookResponse


class WXTCapture(Record):
    query: ObservationDetailQuery
    response: ObservationVersions


class ObservationReadExport(Record):
    synthetic: bool
    captured_at: AwareDatetime
    fxt_searches: list[FXTCapture] = Field(default_factory=list)
    wxt_versions: list[WXTCapture] = Field(default_factory=list)


class OfflineEPObservationProvider:
    """Replay typed captures of the exact query without using it to infer public release."""

    def __init__(self, path: Path | None = None, *, fixture: bool = False):
        self.source: ObservationMode = "fixture" if fixture else "offline"
        self.synthetic = fixture
        self._searches: dict[str, FXTSearchResult] = {}
        self._versions: dict[str, ObservationDetailResult] = {}
        file = (
            files("ep_mcp.adapters").joinpath("data/synthetic_observations.json")
            if fixture
            else path
        )
        if file is None:
            return
        with file.open("rb") as stream:
            content = stream.read(8_000_001)
        if len(content) > 8_000_000:
            raise ValueError("EP observation export exceeds the size limit.")
        export = ObservationReadExport.model_validate_json(content, strict=True)
        if fixture and not export.synthetic:
            raise ValueError("EP observation fixtures must be synthetic.")
        self.synthetic = export.synthetic
        for entry in export.fxt_searches:
            request = fxt_notebook_request(entry.query)
            result = project_fxt_notebook(
                entry.query, entry.response, limit=request.limit
            )
            key = entry.query.model_dump_json()
            if key in self._searches:
                raise ValueError("Duplicate FXT search in the EP observation export.")
            proof = _evidence(
                request.path,
                request.parameters,
                entry.response.model_dump_json().encode(),
                "normalized FXT export",
            )
            proof.retrieved_at = export.captured_at
            self._searches[key] = FXTSearchResult(
                query=entry.query,
                branch=entry.query.branch,
                source=self.source,
                access_scope="authorized",
                synthetic=self.synthetic,
                status="ok",
                submitted_position=request.position,
                submitted_radius_arcsec=request.radius_arcsec,
                observations=result,
                provenance=proof,
            )
        for version in export.wxt_versions:
            query = version.query
            if query.instrument != "WXT" or query.detnam is None:
                raise ValueError(
                    "A WXT navigation capture needs an ObsID and detector."
                )
            key = query.model_dump_json()
            if key in self._versions:
                raise ValueError(
                    "Duplicate WXT navigation query in the EP observation export."
                )
            proof = _evidence(
                VERSIONS_PATH,
                {"obs_id": query.obs_id, "detnam": query.detnam},
                version.response.model_dump_json().encode(),
                "normalized WXT navigation export",
            )
            proof.record_id = query.obs_id
            proof.retrieved_at = export.captured_at
            self._versions[key] = ObservationDetailResult(
                query=query,
                source=self.source,
                synthetic=self.synthetic,
                status="ok",
                navigation_access_scope="release_unverified",
                provenance=proof,
                navigation=_navigation_projection(version.response),
            )

    async def search(self, query: FXTSearchQuery) -> FXTSearchResult:
        result = self._searches.get(query.model_dump_json())
        if result is not None:
            return result.model_copy(deep=True)
        return FXTSearchResult(
            query=query,
            branch=query.branch,
            source=self.source,
            access_scope=None,
            synthetic=self.synthetic,
            status="not_captured",
            detail="This FXT search is absent from the configured observation export.",
        )

    async def navigation(
        self, query: ObservationDetailQuery
    ) -> ObservationDetailResult:
        result = self._versions.get(query.model_dump_json())
        if result is not None:
            return result.model_copy(deep=True)
        return ObservationDetailResult(
            query=query,
            source=self.source,
            synthetic=self.synthetic,
            status="not_captured",
            detail="This WXT navigation query is absent from the configured observation export.",
        )


def fxt_failure(
    query: FXTSearchQuery, error: LiveEPError, *, synthetic: bool
) -> FXTSearchResult:
    status: ObservationStatus
    match error.kind:
        case "authentication" | "forbidden" | "revoked" | "expired":
            status = "access_denied"
        case "not_found":
            status = "not_found"
        case "invalid_response":
            status = "invalid_response"
        case "rejected":
            status = "request_rejected"
        case _:
            status = "unavailable"
    return FXTSearchResult(
        query=query,
        branch=query.branch,
        source="live",
        access_scope=None,
        synthetic=synthetic,
        status=status,
        detail=str(error),
        upstream_status=error.status,
    )
