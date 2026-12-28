"""Invented catalogue cones with analytic positional reference cases."""

import asyncio
import math
from pathlib import Path

import pytest

from ep_mcp.adapters.ep import FixtureEPProvider
from ep_mcp.models import Epoch, Localization, Provenance, ProviderOutcome
from ep_mcp.models.archive import ArchiveQueryResult, Counterpart
from ep_mcp.models.observation import SourceObservation
from ep_mcp.services.association import BackgroundDensity, SearchPolicy, associate
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize


@pytest.fixture
def ep():
    policy = MetadataResolver(
        Path(__file__).resolve().parents[2] / "config/scientific_defaults.yaml"
    )
    ctx = next(FixtureEPProvider(policy).list_candidates()).provenance.context
    observation = normalize(
        SourceObservation(
            id="synthetic", ra=0, dec=0, pos_err=1, obs_time="2026-01-01T12:00:00Z"
        ),
        ctx,
        policy,
    )

    reference = observation.metadata["coordinate_reference"]
    observation.metadata["coordinate_reference"] = reference.model_copy(
        update={"value": "ICRS", "evidence": "Synthetic ICRS geometry"}
    )
    return observation


def source(provider, name, arcsec=0, **kwargs):
    provenance = Provenance(
        evidence_id="synthetic",
        provider=provider,
        record_id=name,
        retrieved_at="2026-01-01T00:00:00Z",
        field_locator=name,
        extraction_method="invented M3 benchmark",
    )
    return Counterpart(
        name=name,
        provenance=[provenance],
        localization=Localization(ra_deg=(arcsec / 3600) % 360, dec_deg=0, original={}),
        **kwargs,
    )


def run(ep, *rows, partial=False, **options):
    class Provider:
        def __init__(self, name):
            self.name = name

        async def cone_search(self, region):
            matches = [r for r in rows if r.provenance[0].provider == self.name]
            truncated = partial and self.name == "NED"
            return ArchiveQueryResult[Counterpart](
                request_id=self.name,
                items=matches,
                truncated=truncated,
                outcome=ProviderOutcome(
                    provider=self.name,
                    operation="cone_search",
                    query=region.model_dump(),
                    status="partial" if truncated else ("ok" if matches else "empty"),
                ),
            )

    return asyncio.run(
        associate(
            ep,
            simbad=Provider("SIMBAD"),
            ned=Provider("NED"),
            gaia=Provider("Gaia"),
            search=SearchPolicy(
                frame="ICRS",
                rationale="synthetic cone with 30 arcsec motion allowance",
                padding_arcsec=30,
            ),
            **options,
        )
    )


def test_single_and_ep_only_reference(ep):
    # On the published containment circle exp(-D²/2) = 1-p exactly.
    out = run(
        ep,
        source("SIMBAD", "HD 1", 60),
        background=BackgroundDensity(
            sources_per_arcsec2=0.001, population_and_estimation="synthetic uniform"
        ),
    )
    assert out.status == "single_candidate"
    assert (
        out.observation.metadata["pos_err_containment_probability"].status == "confirmed"
    )
    r = out.alternatives[0].measurements[0]
    assert r.separation_arcsec == pytest.approx(60)
    assert r.catalogue_covariance_arcsec2 is None
    assert "EP-only" in r.assumptions[-1]
    assert r.density_per_arcsec2 == pytest.approx(0.1 * math.log(10) / (math.pi * 60**2))
    assert r.likelihood_ratio == pytest.approx(1000 * r.density_per_arcsec2)


def test_search_radius_alone_cannot_supply_a_score(ep):
    ep.localization.reported_radius_arcsec = None
    result = run(ep, source("SIMBAD", "synthetic", 10))
    assert result.region.radius == 240
    assert result.ep_sigma_arcsec is None
    assert result.alternatives[0].measurements[0].density_per_arcsec2 is None


def test_cross_ids_ambiguity_and_ranking(ep):
    star = source("SIMBAD", "HD 1", 5, object_type="Star")
    duplicate = source("NED", "star", 5, aliases=("HD   1",))
    agn = source("NED", "AGN", -5, object_type="AGN")
    far = source("NED", "other", 30)
    out = run(ep, far, star, duplicate, agn)
    assert out.status == "ambiguous"
    assert [len(g.measurements) for g in out.alternatives[-1:]] == [1]
    assert out.alternatives[-1].measurements[0].source.name == "other"
    assert sorted(len(g.measurements) for g in out.alternatives) == [1, 1, 2]
    assert all(g.measurements[0].likelihood_ratio is None for g in out.alternatives)
    assert run(ep, star, source("NED", "distinct", 5)).status == "ambiguous"


@pytest.mark.parametrize(
    "partial,status", [(False, "empty_cones"), (True, "incomplete_search")]
)
def test_empty_and_truncation(ep, partial, status):
    out = run(ep, partial=partial)
    assert out.status == status and not out.alternatives
    if partial:
        out = run(ep, source("SIMBAD", "HD 1"), partial=True)
        assert (
            out.status == status
            and len(out.alternatives) == 1
            and out.queries[1].truncated
        )


def test_motion_and_joint_covariance(ep):
    # Two correlated 1-D straight-line fits. Compare scalar variance expansion.
    data = dict(
        ref_epoch=2016.0,
        pmra=2000.0,
        pmdec=0.0,
        ra_error=1000.0,
        dec_error=2000.0,
        pmra_error=100.0,
        pmdec_error=200.0,
        ra_dec_corr=0.25,
        ra_pmra_corr=0.1,
        ra_pmdec_corr=0.0,
        dec_pmra_corr=0.0,
        dec_pmdec_corr=-0.1,
        pmra_pmdec_corr=0.5,
    )
    row = source("Gaia", "Gaia DR3 10", -20, original=data)
    row.localization.reference_epoch = Epoch(format="jyear", value="2016", scale="TCB")
    out = run(ep, row)
    r = out.alternatives[0].measurements[0]
    dt = out.epoch_tcb_jyear - 2016
    assert dt == pytest.approx(10, abs=0.005)
    assert r.separation_arcsec == pytest.approx(abs(2 * dt - 20), abs=1e-6)
    assert r.source.localization.ra_deg > 359
    assert r.propagated_to_tcb_jyear == out.epoch_tcb_jyear
    a, b, c = (
        1 + 0.02 * dt + 0.01 * dt**2,
        0.5 + 0.01 * dt**2,
        4 - 0.08 * dt + 0.04 * dt**2,
    )
    assert r.catalogue_covariance_arcsec2 == pytest.approx((a, b, c))
    v = 60**2 / (2 * math.log(10))
    det = (a + v) * (c + v) - b * b
    assert r.mahalanobis_squared == pytest.approx(
        (c + v) * r.separation_arcsec**2 / det
    )
    del row.original["pmra_error"]
    assert (
        run(ep, row).alternatives[0].measurements[0].catalogue_covariance_arcsec2
        is None
    )


def test_density_ranking_can_reverse_distance_order(ep):
    near = source("SIMBAD", "near", 0)
    far = source("NED", "far", 10)
    for item, radius in [(near, 400), (far, 1)]:
        item.localization.radius_arcsec = radius
        item.localization.confidence = 0.9
    result = run(ep, near, far)
    best = result.alternatives[0].measurements[0]
    assert best.source.name == "far" and best.score_basis == "combined"
    assert result.status == "ambiguous"


def test_conflicting_cross_identifications(ep):
    result = run(
        ep,
        source("SIMBAD", "one", aliases=("HD 2",)),
        source("SIMBAD", "two", aliases=("HD 2",)),
        source("NED", "HD 2"),
    )
    assert len(result.alternatives) == 3
    assert all(
        "Conflicting" in g.measurements[0].assumptions[-1] for g in result.alternatives
    )
