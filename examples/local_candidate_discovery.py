"""Exercise discovery on the first source-labelled row of the local WXT shortcut."""

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ep_mcp.adapters.hiligt import HiligtProvider
from ep_mcp.adapters.xray_surveys import (
    ErositaLimitProvider,
    RosatProvider,
    ErositaProvider,
)
from ep_mcp.services.history import group_history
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
from ep_mcp.models.observation import SourceContext
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.metadata import MetadataResolver

ROOT = Path(__file__).resolve().parents[1]


async def main(wxt_capture: Path | None = None) -> None:
    path = ROOT / "data/wxt_so/wxt_so_shortcut.csv"
    context = SourceContext(
        origin="local workbook",
        release=path.name,
        serializer="native",
        instrument="WXT",
        retrieved_at=datetime.now(UTC),
        synthetic=False,
    )
    rows = load_table(
        path, context, MetadataResolver(ROOT / "config/scientific_defaults.yaml")
    )
    row = next(row for row in rows if row.classification.type == "source")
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
        history = []
        for provider in (
            HiligtProvider("RosatSurvey"),
            HiligtProvider("eROSITA"),
            RosatProvider(),
            ErositaProvider(),
            ErositaLimitProvider(),
        ):
            async with provider:
                history.append(await provider.query_history(cone.center))
        catalogues = [
            await simbad.cone_search(cone),
            await ned.cone_search(cone),
            await gaia.cone_search(cone),
        ]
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
                    g.model_dump(mode="json") for g in group_history(history)
                ],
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
    asyncio.run(main(parser.parse_args().wxt_capture))
