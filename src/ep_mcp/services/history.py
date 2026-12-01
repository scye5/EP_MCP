"""Group historical evidence for a single candidate before counting observations."""

from collections.abc import Iterable
from typing import Literal

from ep_mcp.models import Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    EquatorialPosition,
    XRayMeasurement,
)
from ep_mcp.services.coordinates import separation_arcsec


class HistoryGroup(Record):
    """Alternative measurements remain available with their own units and provenance."""

    basis: Literal["observation_id", "overlapping_dataset", "source_record"]
    key: tuple[str, ...]
    measurements: list[XRayMeasurement]


def group_history(
    results: Iterable[ArchiveQueryResult[XRayMeasurement]],
) -> list[HistoryGroup]:
    """Group evidence for ONE target. An overlapping dataset has unknown observation count.

    RASS identifiers can refer to fields and eRASS1 tile IDs can cover multiple
    detections. DR2 incorporates DR1. Native targeted PSPC products may omit an
    observation ID or use a different naming system from HiLIGT.
    """
    entries: list[tuple[ArchiveQueryResult[XRayMeasurement], XRayMeasurement]] = []
    center = None
    for result in results:
        if not result.items:
            continue
        position = EquatorialPosition.model_validate(
            result.outcome.query.get("position")
        )
        if center is not None and separation_arcsec(position, center) > 1e-6:
            raise ValueError(
                "history grouping requires queries for the same target position"
            )
        center = position
        entries.extend((result, item) for item in result.items)
    providers_by_pointing: dict[str, set[str]] = {}
    for result, m in entries:
        pointing = _pointing(result, m)
        if pointing:
            providers_by_pointing.setdefault(pointing, set()).add(
                result.outcome.provider
            )
    groups: dict[tuple[str, ...], HistoryGroup] = {}
    seen = set()
    for result, m in entries:
        origin = result.outcome.provider
        release = result.outcome.release
        mission = str(m.original.get("archive_mission") or m.mission or origin)
        pointing = _pointing(result, m)
        basis: Literal["overlapping_dataset", "observation_id", "source_record"]
        key: tuple[str, ...]
        if origin == "eROSITA" or origin == "HiLIGT" and mission == "eROSITA":
            key = ("eROSITA", "eRASS surveys including eRASS1")
            basis = "overlapping_dataset"
        elif (
            origin == "ROSAT"
            and release == "2RXS"
            or origin == "HiLIGT"
            and mission == "RosatSurvey"
        ):
            key = ("ROSAT", "RASS")
            basis = "overlapping_dataset"
        elif pointing and len(providers_by_pointing[pointing]) > 1:
            key = ("ROSAT", "pointed", pointing)
            basis = "overlapping_dataset"
        elif m.observation_id:
            key = (mission, m.observation_id)
            basis = "observation_id"
        else:
            key = (origin, release or "", m.provenance[0].record_id)
            basis = "source_record"
        # The same native row/field can be returned by a retried request.
        # Different bands, values and conversion models retain their evidence.
        evidence = m.provenance[0]
        identity = (
            origin,
            evidence.response_sha256,
            evidence.record_id,
            evidence.field_locator,
            m.quantity,
            m.kind,
            m.model_dump_json(exclude={"provenance"}),
        )
        if identity in seen:
            continue
        seen.add(identity)
        if key not in groups:
            groups[key] = HistoryGroup(basis=basis, key=key, measurements=[])
        groups[key].measurements.append(m)
    return list(groups.values())


def _pointing(
    result: ArchiveQueryResult[XRayMeasurement], item: XRayMeasurement
) -> str | None:
    if result.outcome.provider == "ROSAT" and result.outcome.release in (
        "2RXP",
        "PLEIADXRAY (1996)",
    ):
        return item.instrument
    mission = item.original.get("archive_mission")
    if result.outcome.provider == "HiLIGT" and mission in (
        "RosatPointedPSPC",
        "RosatPointedHRI",
    ):
        return "PSPC" if mission == "RosatPointedPSPC" else "HRI"
    return None
