"""Exercise discovery on the first source-labelled row of the local WXT shortcut."""

import argparse
import asyncio
import json
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.xray_surveys import (
    ErositaLimitProvider,
    RosatProvider,
    ErositaProvider,
)
from ep_mcp.adapters.mission_tables import RosatCoverageProvider
from ep_mcp.models import EnergyBand
from ep_mcp.services.history import investigate_history
from ep_mcp.services.assessment import (
    AssessmentEvidence,
    CandidateDossier,
    build_dossier,
    reassess_dossier,
)
from ep_mcp.services.association import SearchPolicy, associate
from ep_mcp.adapters.wxt_notices import WxtNoticeSnapshot
from ep_mcp.adapters.gaia import GaiaProvider
from ep_mcp.adapters.gcn_viewer import GcnViewerProvider
from ep_mcp.adapters.gcn_notices import ClassicNoticeProvider
from ep_mcp.services.report_association import associated_circulars
from ep_mcp.adapters.gcn import GcnProvider
from ep_mcp.adapters.ned import NedProvider
from ep_mcp.adapters.providers import EventArchiveProvider
from ep_mcp.adapters.simbad import AsyncSimbadProvider
from ep_mcp.adapters.table import load_table
from ep_mcp.models.archive import Cone, EquatorialPosition, TimeWindow
from ep_mcp.models.observation import SourceContext, SourceObservation
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.metadata import MeasurementMetadata, MetadataResolver
from ep_mcp.services.normalize import normalize

ROOT = Path(__file__).resolve().parents[1]


async def main(
    wxt_capture: Path | None = None,
    scientific_dossier: bool = False,
    assessment_evidence: AssessmentEvidence | None = None,
    measurement_metadata: MeasurementMetadata | None = None,
) -> None:
    path = ROOT / "data/wxt_so/wxt_so_shortcut.csv"
    context = SourceContext(
        origin="local workbook",
        release=path.name,
        serializer="native",
        instrument="WXT",
        retrieved_at=datetime.now(UTC),
        synthetic=False,
    )
    resolver = MetadataResolver(ROOT / "config/scientific_defaults.yaml")
    rows = load_table(path, context, resolver)
    row = next(row for row in rows if row.classification.type == "source")
    if (
        assessment_evidence is not None
        and assessment_evidence.observation_evidence_id != row.provenance.evidence_id
    ):
        raise ValueError("review belongs to a different observation")
    if measurement_metadata is not None:
        table = row.provenance.table
        row = normalize(
            SourceObservation.model_validate(row.provenance.payload),
            context,
            resolver,
            measurement_metadata,
        )
        row.provenance.table = table
    loc = row.localization
    assert loc.radius_arcsec and loc.radius_arcsec.value and row.timing.obs_time
    cone = Cone(
        center=EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000"),
        radius=loc.radius_arcsec.value,
        unit="arcsec",
    )

    window = TimeWindow(
        start=row.timing.obs_time, end=row.timing.obs_time + timedelta(days=1)
    )
    async with (
        GcnProvider(limit=5) as gcn,
        AsyncSimbadProvider(limit=100, page_size=100, mirror="harvard") as simbad,
        NedProvider(limit=250) as ned,
        GaiaProvider(limit=500, page_size=100, archive="aip") as gaia,
    ):
        events: EventArchiveProvider = gcn
        page = await events.search_events(window)
        pages = [page]
        cursors = set()
        while page.next_cursor and page.next_cursor not in cursors and len(pages) < 10:
            cursors.add(page.next_cursor)
            page = await events.search_events(window, cursor=page.next_cursor)
            pages.append(page)
        trigger_window = TimeWindow(
            start=window.start - timedelta(hours=12),
            end=window.start + timedelta(hours=12),
        )
        notice_results = []
        for mission in ("fermi", "swift", "integral"):
            async with ClassicNoticeProvider(mission) as archive:
                notice_results.append(await archive.search_events(trigger_window))
        async with GcnViewerProvider(limit=10) as viewer:
            viewer_page = await viewer.search_events(trigger_window)
            notice_results.append(viewer_page)
            viewer_links = [
                await viewer.event_circulars(event_id)
                for event_id in sorted(
                    {
                        n.original["evtid"]
                        for n in viewer_page.items
                        if isinstance(n.original.get("evtid"), int)
                    }
                )
            ]
        if wxt_capture is not None:
            notice_results.append(
                await WxtNoticeSnapshot(wxt_capture, synthetic=False).search_events(
                    trigger_window
                )
            )
        circulars = list(
            {
                event.provenance[0].record_id: event
                for page in pages
                for event in page.items
            }.values()
        )
        associations = []
        for search in notice_results:
            for notice in search.items:
                locn = notice.localization
                associations.append(
                    {
                        "notice": notice.provenance[0].record_id,
                        "circulars": associated_circulars(notice, circulars),
                        "candidate_separation_arcsec": separation_arcsec(
                            cone.center,
                            EquatorialPosition(
                                ra_deg=locn.ra_deg, dec_deg=locn.dec_deg, frame="ICRS"
                            ),
                        )
                        if locn
                        else None,
                    }
                )
        # Retrieve later reports under the archive's event identifier. Preserve
        # query outcomes even when a keyword also retrieves unrelated reports.
        direct_ids = {cid for link in associations for cid in link["circulars"]}
        event_ids = sorted(
            {
                c.original["eventId"]
                for c in circulars
                if str(c.original.get("circularId")) in direct_ids
                and isinstance(c.original.get("eventId"), str)
            }
        )
        followups = []
        for event_id in event_ids:
            follow = await events.search_events(name=f'subject:"{event_id}"')
            followups.append(follow)
            for link in associations:
                if any(
                    str(c.original.get("circularId")) in link["circulars"]
                    and c.original.get("eventId") == event_id
                    for c in circulars
                ):
                    link["archive_event_id"] = event_id
                    link["archive_grouped_circulars"] = [
                        str(c.original["circularId"])
                        for c in follow.items
                        if c.original.get("eventId") == event_id
                    ]
        band = row.metadata["flux_energy_band_kev"].value
        target_band = (
            EnergyBand.model_validate(dict(low_kev=band[0], high_kev=band[1]))
            if isinstance(band, list) and len(band) == 2
            else None
        )
        async with AsyncExitStack() as stack:
            providers = [
                await stack.enter_async_context(p)
                for p in (
                    HiligtProvider("RosatSurvey"),
                    HiligtProvider("eROSITA"),
                    RosatProvider(),
                    ErositaProvider(),
                    ErositaLimitProvider(),
                )
            ]
            coverage = await stack.enter_async_context(RosatCoverageProvider())
            investigation = await investigate_history(
                cone, providers, coverage_providers=[coverage], target_band=target_band
            )
        history = investigation.measurements
        association = await associate(
            row,
            simbad=simbad,
            ned=ned,
            gaia=gaia,
            search=SearchPolicy(
                frame="FK5_J2000", rationale="EP equatorial J2000 interpreted as FK5."
            ),
        )
        catalogues = association.queries
    if scientific_dossier:
        dossier = build_dossier(
            association,
            history=investigation,
            gcn_queries=[*pages, *notice_results, *viewer_links, *followups],
            evidence=assessment_evidence,
        )
        print(dossier.model_dump_json(indent=2))
        return
    print(
        json.dumps(
            {
                "provider_summary": [
                    {
                        "provider": r.outcome.provider,
                        "operation": r.outcome.operation,
                        "endpoint": r.endpoint,
                        "status": r.outcome.status,
                        "returned_count": r.returned_count,
                        "total_count": r.total_count,
                        "query_limit": r.query_limit,
                        "query_complete": r.query_complete,
                        "truncated": r.truncated,
                        "warnings": list(
                            dict.fromkeys(
                                [
                                    *r.warnings,
                                    *([r.outcome.detail] if r.outcome.detail else []),
                                ]
                            )
                        ),
                    }
                    for r in [
                        *pages,
                        *notice_results,
                        *viewer_links,
                        *followups,
                        *history,
                        *investigation.coverage,
                        *catalogues,
                    ]
                ],
                "candidate": row.identity.id,
                "observation_utc": window.start.isoformat(),
                "table": row.provenance.table.model_dump(mode="json"),
                "cone": cone.model_dump(),
                "radius_metadata": loc.radius_arcsec.model_dump(),
                "gcn": [p.model_dump(mode="json") for p in pages],
                "viewer_event_circulars": [
                    r.model_dump(mode="json") for r in viewer_links
                ],
                "followup_searches": [r.model_dump(mode="json") for r in followups],
                "history": [r.model_dump(mode="json") for r in history],
                "history_groups": [
                    g.model_dump(mode="json") for g in investigation.groups
                ],
                "history_coverage": [
                    r.model_dump(mode="json") for r in investigation.coverage
                ],
                "history_band_estimates": [
                    r.model_dump(mode="json") for r in investigation.band_estimates
                ],
                "history_methodology": investigation.methodology,
                "ep_photometry": row.photometry.model_dump(mode="json"),
                "measurement_metadata": {
                    k: v.model_dump(mode="json") for k, v in row.metadata.items()
                },
                "wxt_capture": wxt_capture.name if wxt_capture else None,
                "notice_searches": [r.model_dump(mode="json") for r in notice_results],
                "report_associations": associations,
                "containment": row.metadata[
                    "pos_err_containment_probability"
                ].model_dump(),
                "counterpart_status": "unresolved",
                "catalogues": [r.model_dump(mode="json") for r in catalogues],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wxt-capture", type=Path, help="Authorized real v7.3.0 WXT GCN JSONL capture"
    )
    parser.add_argument(
        "--scientific-dossier",
        action="store_true",
        help="Emit the versioned scientific assessment and source evidence as JSON",
    )
    parser.add_argument(
        "--assessment-evidence",
        type=Path,
        help="Local reviewed AssessmentEvidence JSON for this EP snapshot",
    )
    parser.add_argument(
        "--measurement-metadata",
        type=Path,
        help="Local verified MeasurementMetadata JSON for the selected EP row",
    )
    parser.add_argument(
        "--dossier-snapshot",
        type=Path,
        help="Reassess a saved scientific dossier using its captured evidence",
    )
    args = parser.parse_args()
    evidence = (
        AssessmentEvidence.model_validate_json(args.assessment_evidence.read_bytes())
        if args.assessment_evidence
        else None
    )
    measurement = (
        MeasurementMetadata.model_validate_json(args.measurement_metadata.read_bytes())
        if args.measurement_metadata
        else None
    )
    if args.dossier_snapshot:
        if args.wxt_capture or measurement is not None:
            parser.error(
                "snapshot reassessment uses the archived queries and EP metadata"
            )
        snapshot = CandidateDossier.model_validate_json(
            args.dossier_snapshot.read_bytes()
        )
        updated = reassess_dossier(snapshot, evidence)
        print(updated.model_dump_json(indent=2))
    else:
        asyncio.run(
            main(
                args.wxt_capture,
                args.scientific_dossier or evidence is not None,
                evidence,
                measurement,
            )
        )
