"""Exercise the complete investigation with synthetic evidence and reviewable outcomes."""

import asyncio
from contextlib import AsyncExitStack
from dataclasses import replace
from importlib.resources import files

import pytest

from ep_mcp.adapters.ep import FixtureEPProvider
from ep_mcp.adapters.runtime import open_archives
from ep_mcp.config import ServerConfig
from ep_mcp.models.observation import SourceObservation
from ep_mcp.services.assessment import reassess_dossier
from ep_mcp.services.association import SearchPolicy
from ep_mcp.services.candidate_investigation import CandidateInvestigationService
from ep_mcp.services.investigation import GCN_DOSSIER_PAGE_LIMIT, EventSearch, Investigation
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize


def _resolver():
    return MetadataResolver(
        files("ep_mcp.services").joinpath("data/scientific_defaults.yaml")
    )


async def _open_fixture_archives(stack: AsyncExitStack) -> Investigation:
    # Exercise internal synthetic providers without enabling fixture mode in the server.
    config = ServerConfig(archive_mode="offline").model_copy(
        update={"archive_mode": "fixture"}
    )
    return await open_archives(config, stack)


def test_gcn_literal_name_escapes_query_syntax():
    assert EventSearch(name='subject:"GRB"').archive_name() == 'subject:"GRB"'
    assert (
        EventSearch(name="WXT J215152+083352", literal_name=True).archive_name()
        == r'"WXT J215152\+083352"'
    )


@pytest.mark.parametrize(
    "terminal_page, fail, repeated, expected_count, complete",
    [
        (3, False, False, 3, True),
        (2, True, False, 1, False),
        (2, False, True, 1, False),
        (GCN_DOSSIER_PAGE_LIMIT + 1, False, False, GCN_DOSSIER_PAGE_LIMIT, False),
    ],
)
def test_dossier_circular_pagination(
    terminal_page, fail, repeated, expected_count, complete
):
    async def run():
        async with AsyncExitStack() as stack:
            archives = await _open_fixture_archives(stack)
            first = await archives.gcn.run(EventSearch(name="SIM-001"))
            cursors = []

            async def page(context: EventSearch):
                assert context.name == "SIM-001"
                cursors.append(context.cursor)
                number = len(cursors)
                if number == 2 and fail:
                    return archives.gcn.skipped({}, "unavailable", "Fixture timeout.")
                has_more = number < terminal_page
                result = first.model_copy(deep=True)
                result.request_id = f"fixture:{number}"
                result.outcome.status = "partial" if has_more else "ok"
                result.next_cursor = f"fixture:{number + 1}" if has_more else None
                result.total_count = terminal_page
                result.truncated = has_more
                if not repeated:
                    result.items[0].provenance[0].record_id = f"fixture:{number}"
                return result

            paged = replace(archives, gcn=replace(archives.gcn, invoke=page))
            result = await paged.event_context(EventSearch(name="SIM-001"))

        assert cursors == [None, *[f"fixture:{p}" for p in range(2, len(cursors) + 1)]]
        assert result.returned_count == expected_count
        assert result.query_complete == complete
        assert len(result.outcome.query["page_requests"]) == len(cursors)
        if fail:
            assert result.next_cursor == "fixture:2"
        if repeated:
            assert "GCN Circular repeated across pages." in result.warnings

    asyncio.run(run())


def test_ambiguity_and_exact_repeats_keep_distinct_evidence():
    async def run():
        policy = _resolver()
        ep = FixtureEPProvider(policy)
        async with AsyncExitStack() as stack:
            archives = await _open_fixture_archives(stack)
            simbad = archives.simbad.call
            rosat, *other_surveys = archives.surveys

            async def repeat_star(region):
                result = await simbad.run(region)
                (star,) = result.items
                result.items.append(
                    star.model_copy(
                        update={
                            "provenance": [
                                star.provenance[0].model_copy(
                                    update={"evidence_id": "synthetic:repeat-star"}
                                )
                            ],
                        }
                    )
                )
                return result

            async def other_counterpart(region):
                result = await archives.ned.call.run(region)
                (star,) = (await simbad.run(region)).items
                direction = star.localization.model_copy(update={"ra_deg": 2.01})
                result.items = [
                    star.model_copy(
                        update={
                            "name": "Synthetic Seyfert B",
                            "object_type": "Sy1",
                            "localization": direction,
                            "provenance": [
                                star.provenance[0].model_copy(
                                    update={
                                        "provider": "NED",
                                        "record_id": "synthetic-sy-b",
                                        "evidence_id": "synthetic:NED:sy-b",
                                    }
                                )
                            ],
                        }
                    )
                ]
                result.outcome.status = "ok"
                return result

            async def repeat_xray(region):
                result = await rosat.run(region)
                (measurement,) = result.items
                result.items.append(
                    measurement.model_copy(
                        update={
                            "provenance": [
                                measurement.provenance[0].model_copy(
                                    update={"evidence_id": "synthetic:repeat-xray"}
                                )
                            ],
                        }
                    )
                )
                return result

            service = CandidateInvestigationService(
                ep,
                policy,
                replace(
                    archives,
                    simbad=replace(
                        archives.simbad, call=replace(simbad, invoke=repeat_star)
                    ),
                    ned=replace(
                        archives.ned,
                        call=replace(archives.ned.call, invoke=other_counterpart),
                    ),
                    surveys=(replace(rosat, invoke=repeat_xray), *other_surveys),
                ),
                fixture_archives=True,
            )
            result = await service.investigate(
                candidate_id="SIM-001",
                history_counterpart_id="NED/synthetic-v1/synthetic-sy-b",
            )
            assert result is not None
            dossier = result.dossier
            assert dossier.triage == "multiple_returned_candidates"
            assert dossier.association.status == "ambiguous"
            assert len(dossier.association.queries[0].items) == 2
            first, second = dossier.association.alternatives
            assert [row.source.name for row in first.measurements] == [
                "Synthetic Star A"
            ]
            assert len(first.measurements[0].source.provenance) == 2
            assert second.measurements[0].source.name == "Synthetic Seyfert B"
            assert len(dossier.hypotheses) == 5
            assert all(
                row.status == "insufficient_evidence" for row in dossier.hypotheses
            )
            assert any(
                row.host_agn_status == "catalogued_agn" for row in dossier.hypotheses
            )
            assert dossier.history is not None
            source_rows = [
                row
                for group in dossier.history.groups
                for row in group.measurements
                if row.kind == "detection"
            ]
            assert len(source_rows) == 1 and len(source_rows[0].provenance) == 2
            assert len(dossier.historical_variability) == 4
            selected = dossier.counterpart_history
            assert (
                selected
                and not selected.reused_candidate_center
                and selected.position.ra_deg == 2.01
            )
            assert [query.outcome.status for query in selected.measurements] == [
                "empty",
                "empty",
                "empty",
            ]
            assert not selected.groups
            assert (
                reassess_dossier(dossier).canonical_json() == dossier.canonical_json()
            )

    asyncio.run(run())


def test_missing_metadata_preserves_dossier_and_qualified_gcn_context():
    async def run():
        policy = _resolver()
        ep = FixtureEPProvider(policy)
        async with AsyncExitStack() as stack:
            archives = await _open_fixture_archives(stack)
            service = CandidateInvestigationService(
                ep, policy, archives, fixture_archives=True
            )
            result = await service.investigate(
                candidate_id="SIM-002", gcn=EventSearch(name="SIM-001")
            )
            assert result is not None
            dossier = result.dossier
            assert dossier.association.observation.identity.id == "SIM-002"
            assert (
                dossier.triage == "incomplete_search"
                and dossier.association.region is None
            )
            assert not dossier.association.alternatives
            assert {query.outcome.status for query in dossier.association.queries} == {
                "not_queried"
            }
            assert dossier.history and dossier.history.region is None
            assert {query.outcome.status for query in dossier.history.measurements} == {
                "not_queried"
            }
            assert dossier.gcn_queries[0].items[0].qualification
            assert (
                dossier.association.observation.metadata["flux_absorption"].value
                is None
            )
            assert "EP energy flux is missing." in dossier.limitations

            context = next(ep.list_candidates()).provenance.context
            pos_only = normalize(
                SourceObservation(id="user-case", ra=2, dec=-4), context.model_copy(update={"instrument": None}), policy
            )
            missing_radius = await service.investigate(observation=pos_only)
            assert (
                missing_radius is not None
                and missing_radius.dossier.association.region is None
            )
            assert (
                "uncertainty"
                in missing_radius.dossier.association.queries[0].outcome.detail
            )
            override = await service.investigate(
                observation=pos_only,
                search=SearchPolicy(
                    frame="FK5_J2000",
                    radius_override_arcsec=90,
                    rationale="Test override",
                ),
                history_counterpart_id="SIMBAD/synthetic-v1/synthetic-star-a",
            )
            assert (
                override is not None and override.dossier.association.region is not None
            )
            assert override.dossier.association.ep_sigma_arcsec is None
            assert override.dossier.association.epoch_tcb_jyear is None
            assert override.dossier.counterpart_history.reused_candidate_center
            assert override.dossier.counterpart_history.measurements == []
            assert all(
                row.status == "insufficient_evidence"
                for row in override.dossier.hypotheses
            )

    asyncio.run(run())


def test_unusable_catalogue_astrometry_preserves_other_archive_evidence():
    async def run():
        policy = _resolver()
        ep = FixtureEPProvider(policy)
        async with AsyncExitStack() as stack:
            archives = await _open_fixture_archives(stack)

            async def malformed_gaia(region):
                result = await archives.gaia.call.run(region)
                (star,) = (await archives.simbad.call.run(region)).items
                result.outcome.status = "ok"
                result.items = [
                    star.model_copy(
                        update={
                            "provenance": [
                                star.provenance[0].model_copy(
                                    update={
                                        "provider": "Gaia",
                                        "evidence_id": "synthetic:invalid-gaia-epoch",
                                    }
                                )
                            ],
                        }
                    )
                ]
                return result

            service = CandidateInvestigationService(
                ep,
                policy,
                replace(
                    archives,
                    gaia=replace(
                        archives.gaia,
                        call=replace(archives.gaia.call, invoke=malformed_gaia),
                    ),
                ),
                fixture_archives=True,
            )
            result = await service.investigate(candidate_id="SIM-001")
            assert result.dossier.triage == "incomplete_search"
            assert len(result.dossier.association.alternatives) == 1
            bad = result.dossier.association.queries[2]
            assert bad.outcome.status == "partial" and bad.items
            assert "omitted from ranking" in bad.warnings[0]
            assert result.dossier.history is not None and result.dossier.history.groups

    asyncio.run(run())


def test_archive_limits_independent_of_candidate_search_frame():
    async def run():
        policy = _resolver()
        ep = FixtureEPProvider(policy)
        async with AsyncExitStack() as stack:
            archives = await _open_fixture_archives(stack)
            service = CandidateInvestigationService(ep, policy, archives)
            for frame in ("ICRS", "FK5_J2000"):
                result = await service.investigate(
                    candidate_id="SIM-001", search=SearchPolicy(frame=frame, rationale="frame test")
                )
                limits = {
                    row.observation_id
                    for group in result.dossier.history.groups
                    for row in group.measurements
                    if row.kind == "upper_limit"
                }
                assert limits == {
                    "synthetic-RosatSurvey-limit", "synthetic-eROSITA-limit", "synthetic-eRASS1-limit"
                }

    asyncio.run(run())
