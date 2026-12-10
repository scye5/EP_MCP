"""Scope FXT notebook rows and route time-filtered searches to coverage."""

from dataclasses import dataclass

from ep_mcp.adapters.ep_coverage import EPCoverageProvider
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.ep_coverage import CoverageQuery
from ep_mcp.models.ep_observations import (
    FXTNotebookResponse,
    FXTObservationRecord,
    FXTObservationSelection,
    FXTReportedFlux,
    FXTSearchQuery,
    FXTSearchResult,
    FXTSourceMeasurement,
)
from ep_mcp.services.coordinates import transform

FXT_POSITION_PATH = "/ep/data_center/api/fxt_observations_by_position"
FXT_SOURCE_PATH = "/ep/data_center/api/source/{source_id}/fxt_observations"
FXT_DEFAULT_LIMIT = 100
FXT_DEFAULT_RADIUS = 60
SOURCE_RECORD_TYPES = {"so", "fxt_so", "source_observation", "fxt_source_observation"}
POINTING_RECORD_TYPES = {"pointing", "target_observation", "fxt_detection"}


@dataclass(frozen=True)
class FXTNotebookRequest:
    path: str
    parameters: dict[str, str]
    limit: int
    position: EquatorialPosition | None = None
    radius_arcsec: float | None = None


def fxt_notebook_request(query: FXTSearchQuery) -> FXTNotebookRequest:
    if query.window is not None:
        raise ValueError("The notebook FXT search does not accept time bounds.")
    limit = query.limit or FXT_DEFAULT_LIMIT
    if query.position is None:
        return FXTNotebookRequest(
            FXT_SOURCE_PATH.format(source_id=query.source_id),
            {"limit": str(limit)},
            limit,
        )
    # The notebook coordinate frame is not stated. Use the project's J2000 convention.
    position = (
        query.position
        if query.position.frame == "FK5_J2000"
        else transform(query.position, "FK5_J2000")
    )
    radius = query.radius_arcsec or FXT_DEFAULT_RADIUS
    return FXTNotebookRequest(
        FXT_POSITION_PATH,
        {
            "ra": str(position.ra_deg),
            "dec": str(position.dec_deg),
            "radius_arcsec": str(radius),
            "limit": str(limit),
        },
        limit,
        position,
        radius,
    )


def project_fxt_notebook(
    query: FXTSearchQuery, response: FXTNotebookResponse, *, limit: int
) -> FXTObservationSelection:
    """Carry query-wide counts and keep ambiguous rows out of the measurement list."""
    data = response.data
    if (
        (query.branch == "position") != (data.match_type == "position")
        or (data.source_id is not None and data.source_id != query.source_id)
        or (data.limit is not None and data.limit != limit)
        or len(data.items) != data.count
        or data.total < data.count
        or data.observation_count > limit
        or data.total_observations < data.observation_count
        or data.truncated != (data.observation_count < data.total_observations)
    ):
        raise ValueError(
            "FXT response does not agree with the query or its reported counts."
        )

    pointings = []
    measurements = []
    unclassified = []
    for native in data.items:
        row = FXTObservationRecord.model_validate(native, strict=True)
        record_type = (row.record_type or "").lower()
        if (
            query.branch == "position"
            or row.spatial_match == "fov_coverage"
            or record_type in POINTING_RECORD_TYPES
        ):
            pointings.append(row)
        elif (
            row.record_id is not None
            and row.source_id is not None
            and row.source_id == query.source_id
            and (
                record_type in SOURCE_RECORD_TYPES
                or row.spatial_match == "source_association"
            )
        ):
            value = native.get("flux")
            unit = native.get("flux_unit")
            flux = None
            if (isinstance(value, (int, float)) and not isinstance(value, bool)) or (
                isinstance(value, str) and value.strip()
            ):
                flux = FXTReportedFlux(
                    native_value=value,
                    native_unit=unit if isinstance(unit, str) else None,
                )
            measurements.append(
                FXTSourceMeasurement.model_validate(
                    row.model_dump() | {"flux": flux}, strict=True
                )
            )
        else:
            unclassified.append(row)

    unique_obsids = {
        row.obs_id for group in (pointings, measurements, unclassified) for row in group
    }
    if len(unique_obsids) != data.observation_count:
        raise ValueError(
            "FXT response does not agree with its reported distinct ObsID count."
        )
    return FXTObservationSelection(
        match_type=data.match_type,
        pointings=pointings,
        source_measurements=measurements,
        unclassified_records=unclassified,
        count=data.count,
        total=data.total,
        observation_count=data.observation_count,
        total_observations=data.total_observations,
        limit=limit,
        truncated=data.truncated,
        download_authorization=data.download_authorization,
    )


async def search_public_fxt_coverage(
    query: FXTSearchQuery,
    provider: EPCoverageProvider,
) -> FXTSearchResult:
    assert query.position is not None and query.window is not None
    position = (
        query.position
        if query.position.frame == "ICRS"
        else transform(query.position, "ICRS")
    )
    request = CoverageQuery(
        instrument="FXT",
        ra_deg=position.ra_deg,
        dec_deg=position.dec_deg,
        start_time=query.window.start,
        end_time=query.window.end,
        page_size=query.page_size or 20,
        cursor=query.cursor,
    )
    result = await provider.query_coverage(request)
    return FXTSearchResult(
        query=query,
        branch="public_coverage",
        source=result.source,
        access_scope="public_data",
        synthetic=result.synthetic,
        status=result.status,
        detail=result.detail,
        upstream_status=result.upstream_status,
        submitted_position=position,
        provenance=result.provenance,
        coverage=result,
    )
