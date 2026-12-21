"""Synthetic source, event and reviewed-evidence benchmarks."""

import math
from pathlib import Path

import pytest

from ep_mcp.adapters.ep import FixtureEPProvider
from ep_mcp.models import EnergyBand, Epoch, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    EquatorialPosition,
    EventRecord,
    NativeQuantity,
    XRayMeasurement,
)
from ep_mcp.models.observation import SourceObservation
from ep_mcp.models.remote_archive import ArchiveEvidence, ArchiveLookup
from ep_mcp.models import Localization
from ep_mcp.services.assessment import (
    AgnEventDiagnostic,
    AgnHostDiagnostic,
    AssessmentEvidence,
    CandidateDossier,
    CounterpartReview,
    DossierReview,
    EPFluxUncertainty,
    FlareBin,
    FlarePopulation,
    HistoryAttribution,
    PowerLawSpectrum,
    ProcessedFlare,
    StellarDistance,
    StellarPhotometry,
    build_dossier,
    reassess_dossier,
)
from ep_mcp.services.association import (
    Association,
    AssociationResult,
    PositionEstimate,
    SearchPolicy,
)
from ep_mcp.services.history import HistoricalInvestigation, HistoryGroup
from ep_mcp.services.metadata import MetadataResolver, MeasurementMetadata
from ep_mcp.services.normalize import normalize

BAND = EnergyBand(low_kev=0.5, high_kev=4)
REGION = Cone(
    center=EquatorialPosition(ra_deg=10, dec_deg=1, frame="ICRS"),
    radius=1,
    unit="arcmin",
)


def proof(name, provider="synthetic review"):
    return Provenance(
        evidence_id=name,
        provider=provider,
        record_id=name,
        retrieved_at="2025-01-01T00:00:00Z",
        field_locator=name,
        extraction_method="invented benchmark",
    )


def group(name, label, provider, **data):
    row = Counterpart(
        name=name, object_type=label, provenance=[proof(name, provider)], **data
    )
    return Association(
        identifiers=[name],
        measurements=[PositionEstimate(source=row, icrs=REGION.center)],
    )


def association(*groups, absorption="unabsorbed"):
    resolver = MetadataResolver(
        Path(__file__).resolve().parents[2] / "config/scientific_defaults.yaml"
    )
    ctx = next(FixtureEPProvider(resolver).list_candidates()).provenance.context
    obs = normalize(
        SourceObservation(
            id="SYNTH",
            ra=10,
            dec=1,
            pos_err=1,
            flux=1e-10,
            obs_time="2025-01-01T00:00:00Z",
        ),
        ctx,
        resolver,
        MeasurementMetadata(
            evidence="synthetic flux provenance",
            flux_energy_band_kev=(BAND.low_kev, BAND.high_kev),
            flux_statistic="peak",
            flux_absorption=absorption,
        ),
    )
    return AssociationResult(
        observation=obs,
        search=SearchPolicy(frame="ICRS", rationale="synthetic"),
        region=REGION,
        epoch_tcb_jyear=None,
        ep_sigma_arcsec=20,
        background=None,
        queries=[],
        alternatives=list(groups),
        status="ambiguous"
        if len(groups) > 1
        else ("single_candidate" if groups else "empty_cones"),
    )


def test_allwise_neighbours_preserve_ambiguity_and_assessment():
    groups = [
        group(name, label, provider,
              localization=Localization(ra_deg=10+offset/3600, dec_deg=1, original={}))
        for name,label,provider,offset in [
            ("WISEA synthetic","QSO","NED",0),
            ("synthetic star","*","Gaia",1),
            ("synthetic object","*","SIMBAD",-1),
            ("distant","*","SIMBAD",10),
        ]
    ]
    a = association(*groups)
    original = build_dossier(a)
    row = dict(source_id="A",ra=10.,dec=1.,ph_qual="AAAU",cc_flags="0000",
               ext_flg="0",w1_mag=14.,w2_mag=13.,w3_mag=10.)
    wise = ArchiveEvidence(
        lookup=ArchiveLookup(dataset="allwise",position=REGION.center,radius_arcsec=60.),
        route="nadc",endpoint="synthetic",operation="query_allwise",
        retrieved_at="2025-01-01T00:00:00Z",warnings=[],status="partial",
        records=[row,dict(row,source_id="B",ra=10.0005)],
    )
    dossier = build_dossier(a,allwise=wise,allwise_radius_arcsec=2.)
    assert dossier.infrared.linked_groups==3
    assert dossier.infrared.sources[0].w2_w3.value_mag==3.
    agn=[h for h in dossier.hypotheses if h.name=="agn_activity"]
    links=[m for h in agn for m in h.infrared_matches]
    assert {m.catalogue for m in links}=={"SIMBAD","NED","Gaia"}
    assert all(m.ambiguous for m in links)
    assert len(links)==5 and sum(m.wise_designation for m in links)==2
    assert not next(h for h in agn if "distant" in h.identifiers).infrared_matches
    assert [(h.rank,h.host_agn_status,h.status) for h in original.hypotheses]==[
        (h.rank,h.host_agn_status,h.status) for h in dossier.hypotheses]
    assert reassess_dossier(dossier).canonical_json()==dossier.canonical_json()


def review(a, **kw):
    return AssessmentEvidence(
        observation_evidence_id=a.observation.provenance.evidence_id, **kw
    )


@pytest.mark.parametrize("ratio", [0.01, 3.1])
def test_competing_star_and_quasar(ratio):
    a = association(
        group(
            "star",
            "Star",
            "Gaia",
            original={"r_med_geo": 10, "r_lo_geo": 9, "r_hi_geo": 12},
        ),
        group("quasar", "QSO", "NED", redshift=0.1, redshift_error=0.01),
    )
    d = build_dossier(a)
    first = [h for h in d.hypotheses if h.rank == 1]
    assert {h.name for h in first} == {"stellar_flare", "agn_activity"}
    assert all(h.status == "insufficient_evidence" for h in first)
    evidence = review(
        a,
        counterparts=[
            CounterpartReview(
                identifier="star",
                association_evidence=proof("localization"),
                flare_population=FlarePopulation(
                    reference=proof("invented reference"),
                    applicability_review=proof("review"),
                    band=BAND,
                    statistic="peak",
                    absorption="unabsorbed",
                    lx_min_erg_s=1e29,
                    lx_max_erg_s=2e30,
                ),
                stellar_photometry=StellarPhotometry(
                    source=proof("processed excess fluence"),
                    band=BAND,
                    excess_fluence_erg_cm2=1e-6,
                    bolometric_flux_erg_cm2_s=1e-10 / ratio,
                ),
            )
        ],
    )
    result = build_dossier(a, evidence=evidence)
    assert CandidateDossier.model_validate_json(result.model_dump_json()) == result
    assert result.triage == "multiple_returned_candidates"
    h = result.hypotheses[0]
    assert h.name == "stellar_flare" and h.status == "plausible"
    (lum,) = h.luminosities
    expected = 4 * math.pi * (10 * 3.08567758149e18) ** 2 * 1e-10
    assert lum.value_erg_s == pytest.approx(expected)
    assert lum.distance_bounds_erg_s == pytest.approx(
        (0.81 * expected, 1.44 * expected)
    )
    assert lum.excess_energy_erg == pytest.approx(expected * 1e4)
    assert h.lx_over_lbol == pytest.approx(ratio)
    if ratio > 1:
        assert any("1007.5300" in reason for reason in h.reasons)
    assert any(
        h.host_agn_status == "catalogued_agn" and h.rank == 2 for h in result.hypotheses
    )


def test_agn_redshift_and_spectral_scope():
    a = association(group("q", "QSO", "NED", redshift=0.1, redshift_error=0.01))
    ev = review(
        a,
        counterparts=[
            CounterpartReview(
                identifier="q",
                association_evidence=proof("localization"),
                nuclear_activity_evidence=proof("independent nuclear activity"),
            )
        ],
        ep_spectrum=PowerLawSpectrum(
            source=proof("synthetic unbroken spectrum"),
            photon_index=3,
            valid_band=EnergyBand(low_kev=0.4, high_kev=4),
        ),
    )
    h = build_dossier(a, evidence=ev).hypotheses[0]
    assert h.status == "plausible" and h.name == "agn_activity"
    (lum,) = h.luminosities
    assert lum.distance_pc / 1e6 == pytest.approx(475.82, abs=0.02)
    assert lum.rest_frame_value_erg_s == pytest.approx(lum.value_erg_s * 1.1)
    assert lum.distance_bounds_erg_s[0] < lum.value_erg_s < lum.distance_bounds_erg_s[1]
    ev.ep_spectrum.valid_band = BAND
    assert (
        build_dossier(a, evidence=ev)
        .hypotheses[0]
        .luminosities[0]
        .rest_frame_value_erg_s
        is None
    )


def test_ned_seyfert_activity_is_host_evidence():
    a = association(group("galaxy", "G", "NED", classifications={"activity": "Sy 1"}))
    h = build_dossier(a).hypotheses[0]
    assert h.host_agn_status == "catalogued_agn"
    assert h.transient_agn_assessment == "insufficient_evidence"


@pytest.mark.parametrize("label", ["G", "CV*", "unclassified"])
def test_soft_flux_does_not_classify(label):
    d = build_dossier(
        association(group("x", label, "NED", redshift=0.1), absorption=None)
    )
    assert all(
        h.status == "insufficient_evidence" and not h.luminosities for h in d.hypotheses
    )
    assert all(h.host_agn_status != "catalogued_agn" for h in d.hypotheses)


def test_incomplete_and_mismatched_review():
    a = association(group("star", "Star", "Gaia", original={"parallax": -3}))
    a.status = "incomplete_search"
    assert "Counterpart search incomplete." in build_dossier(a).limitations
    assert not build_dossier(a).hypotheses[0].luminosities
    with pytest.raises(ValueError, match="different observation"):
        build_dossier(
            a, evidence=AssessmentEvidence(observation_evidence_id="unrelated")
        )
    with pytest.raises(ValueError, match="distinct counterpart"):
        build_dossier(
            a,
            evidence=review(
                a,
                counterparts=[
                    CounterpartReview(
                        identifier="absent", association_evidence=proof("review")
                    )
                ],
            ),
        )


def history(m):
    return HistoricalInvestigation(
        region=REGION,
        measurements=[],
        coverage=[],
        groups=[
            HistoryGroup(basis="source_record", key=("synthetic",), measurements=[m])
        ],
        target_band=BAND,
        band_estimates=[],
    )


@pytest.mark.parametrize("kind", ["upper_limit", "detection"])
def test_attributed_variability(kind):
    a = association()
    m = XRayMeasurement(
        kind=kind,
        quantity="energy_flux",
        measurement=NativeQuantity(
            value=2e-11, unit="erg cm^-2 s^-1", error_minus=1e-11, error_plus=2e-11
        ),
        epoch=Epoch(value="2012-01-01T00:00:00", format="ISO 8601", scale="UTC"),
        absorption="absorption corrected",
        band=BAND,
        confidence=0.95,
        provenance=[proof("specific flux field")],
    )
    ev = review(
        a,
        same_source_history=[
            HistoryAttribution(
                measurement=m.provenance[0],
                attribution=proof("counterpart and aperture"),
            )
        ],
    )

    def compare(evidence=ev):
        return build_dossier(
            a, history=history(m), evidence=evidence
        ).historical_variability[0]

    assert compare(None).factor is None
    v = compare()
    assert v.factor == pytest.approx(5)
    if kind == "upper_limit":
        assert (
            v.status == "lower_bound"
            and v.historical.confidence == 0.95
            and v.historical_error_interval is None
        )
    else:
        assert (
            v.status == "epoch_ratio"
            and v.historical_error_interval == pytest.approx((2.5, 10))
        )
    m.measurement.value = 0
    assert compare().status == "not_comparable"
    m.measurement.value = 2e-11
    m.absorption = None
    assert compare().factor is None
    m.absorption = "unabsorbed"
    m.end_epoch = Epoch(value="2026-02-01T00:00:00", format="ISO 8601", scale="UTC")
    assert compare().factor is None
    m.end_epoch = None
    m.epoch.scale = None
    assert compare().factor is None


def test_conflicting_labels_and_reviewed_population_mismatch():
    star = group(
        "S", "Star", "Gaia", original={"r_med_geo": 10, "r_lo_geo": 9, "r_hi_geo": 12}
    )
    a = association(star)
    population = FlarePopulation(
        reference=proof("reference"),
        applicability_review=proof("review"),
        band=BAND,
        statistic="mean",
        absorption="unabsorbed",
        lx_min_erg_s=1e29,
        lx_max_erg_s=1e33,
    )
    ev = review(
        a,
        counterparts=[
            CounterpartReview(
                identifier="S",
                association_evidence=proof("location"),
                flare_population=population,
            )
        ],
    )
    assert build_dossier(a, evidence=ev).hypotheses[0].status == "insufficient_evidence"
    population.statistic = "peak"
    population.lx_max_erg_s = 1.3e30
    assert build_dossier(a, evidence=ev).hypotheses[0].status == "insufficient_evidence"
    star.measurements.extend(group("S", "QSO", "NED").measurements)
    result = build_dossier(a, evidence=ev)
    assert any(h.host_agn_status == "conflicting" for h in result.hypotheses)
    assert all(h.status == "insufficient_evidence" for h in result.hypotheses)


def test_reviewed_stellar_distance_and_processed_flare():
    a = association(group("nearby star", "Star", "SIMBAD"))
    curve = ProcessedFlare(
        baseline_erg_cm2_s=2e-11,
        baseline_source=proof("quiescent spectrum"),
        bins=[
            FlareBin(start_seconds=0, end_seconds=10, mean_flux_erg_cm2_s=1e-10),
            FlareBin(start_seconds=20, end_seconds=25, mean_flux_erg_cm2_s=1e-11),
        ],
    )
    ev = review(
        a,
        ep_flux_uncertainty=EPFluxUncertainty(
            source=proof("EP flux errors"), error_minus=3e-11, error_plus=5e-11
        ),
        counterparts=[
            CounterpartReview(
                identifier="nearby star",
                association_evidence=proof("astrometric review"),
                stellar_distance=StellarDistance(
                    value_pc=20, bounds_pc=(18, 25), source=proof("published distance")
                ),
                stellar_photometry=StellarPhotometry(
                    band=BAND,
                    source=proof("processed EP light curve"),
                    processed_flare=curve,
                ),
            )
        ],
    )
    dossier = build_dossier(a, evidence=ev)
    h = next(h for h in dossier.hypotheses if h.name == "stellar_flare")
    (lum,) = h.luminosities
    assert lum.distance_method == "reviewed stellar distance"
    assert lum.flux_bounds_erg_s == pytest.approx(
        (0.7 * lum.value_erg_s, 1.5 * lum.value_erg_s)
    )
    assert lum.endpoint_bounds_erg_s == pytest.approx(
        (0.7 * 0.9**2 * lum.value_erg_s, 1.5 * 1.25**2 * lum.value_erg_s)
    )
    assert h.excess_fluence_erg_cm2 == pytest.approx(7.5e-10)
    assert lum.excess_energy_erg == pytest.approx(7.5 * lum.value_erg_s)
    assert lum.excess_energy_distance_bounds_erg == pytest.approx(
        (0.9**2 * lum.excess_energy_erg, 1.25**2 * lum.excess_energy_erg)
    )
    assert h.status == "insufficient_evidence"
    assert a.observation.metadata["flux_energy_band_kev"].status == "confirmed"
    a.observation.photometry.flux = None
    (estimate,) = build_dossier(a, evidence=ev).hypotheses[0].luminosities
    assert estimate.value_erg_s is None
    assert estimate.excess_energy_erg == lum.excess_energy_erg
    with pytest.raises(ValueError, match="nonoverlapping"):
        ProcessedFlare(
            baseline_erg_cm2_s=0,
            baseline_source=proof("baseline"),
            bins=curve.bins[::-1],
        )


def test_reviewed_host_and_event_evidence_rank_separately():
    a = association(group("galaxy", "G", "NED", redshift=0.1))
    gcn = ArchiveQueryResult[EventRecord](
        request_id="synthetic GCN",
        outcome=ProviderOutcome(
            provider="synthetic GCN", operation="reports", query={}, status="ok"
        ),
        items=[
            EventRecord(
                qualification="possible counterpart", provenance=[proof("report")]
            )
        ],
    )
    review_record = CounterpartReview(
        identifier="galaxy",
        association_evidence=proof("nuclear localization"),
        agn_host_diagnostics=[
            AgnHostDiagnostic(
                kind="optical_spectroscopy",
                interpretation="supports_agn",
                rationale="Reviewed broad-line spectrum.",
                source=proof("spectrum"),
            )
        ],
    )
    ev = review(
        a,
        counterparts=[review_record],
        review_history=[
            DossierReview(source=proof("reviewer"), decision="Keep alternatives open")
        ],
    )
    host_only = build_dossier(a, gcn_queries=[gcn], evidence=ev)
    h = host_only.hypotheses[0]
    assert h.host_agn_status == "supporting_evidence"
    assert h.transient_agn_assessment == "insufficient_evidence"
    diagnostic = AgnEventDiagnostic(
        interpretation="supports_agn_origin",
        rationale="Reviewed contemporaneous nuclear activity linked to the EP event.",
        source=proof("event diagnostic"),
    )
    review_record.agn_event_diagnostics.append(diagnostic)
    dossier = build_dossier(a, gcn_queries=[gcn], evidence=ev)
    assert dossier.hypotheses[0].transient_agn_assessment == "supported"
    assert dossier.hypotheses[0].rank == 1
    assert dossier.gcn_queries[0].items[0].qualification == "possible counterpart"
    assert CandidateDossier.model_validate_json(dossier.model_dump_json()) == dossier
    revised_evidence = ev.model_copy(deep=True)
    revised_evidence.counterparts[0].agn_event_diagnostics[
        0
    ].interpretation = "disfavors_agn_origin"
    second_decision = DossierReview(
        source=proof("second reviewer"), decision="Prefer an offset origin"
    )
    revised_evidence.review_history = [second_decision]
    revised = reassess_dossier(dossier, revised_evidence)
    assert revised.hypotheses[-1].transient_agn_assessment == "disfavored"
    assert revised.hypotheses[-1].host_agn_status == "supporting_evidence"
    assert revised.reviewed_evidence.review_history == [
        *ev.review_history,
        second_decision,
    ]
    assert revised.gcn_queries == dossier.gcn_queries


def test_historical_flux_conversion_quality_and_conservative_intervals():
    a = association()
    m = XRayMeasurement(
        kind="detection",
        quantity="energy_flux",
        measurement=NativeQuantity(
            value=4e-11, unit="erg cm^-2 s^-1", error_minus=2e-11, error_plus=4e-11
        ),
        epoch=Epoch(value="2012-02-01T00:00:00", format="ISO 8601", scale="UTC"),
        absorption="unabsorbed",
        band=EnergyBand(low_kev=0.25, high_kev=8),
        photon_index=2,
        spectral_model="power law",
        quality_flags=("synthetic nearby source",),
        provenance=[proof("native flux field")],
    )
    link = HistoryAttribution(
        measurement=m.provenance[0],
        attribution=proof("source attribution"),
        quiescent_baseline=True,
    )
    ev = review(
        a,
        same_source_history=[link],
        ep_flux_uncertainty=EPFluxUncertainty(
            source=proof("EP errors"), error_minus=2e-11, error_plus=3e-11
        ),
    )

    def compare():
        return build_dossier(a, history=history(m), evidence=ev).historical_variability[
            0
        ]

    assert compare().status == "not_comparable"
    link.quality_review = proof("blend ruled out by independent review")
    analysis = compare()
    assert analysis.status == "quiescent_ratio"
    assert analysis.history_group_key == ("synthetic",)
    assert analysis.band_factor == pytest.approx(0.6)
    assert analysis.compared_flux.value == pytest.approx(2.4e-11)
    assert analysis.historical.measurement.value == 4e-11
    assert analysis.endpoint_interval == pytest.approx((8 / 4.8, 13 / 1.2))
    m.end_epoch, m.epoch = m.epoch, None
    assert compare().status == "not_comparable"
    m.epoch, m.end_epoch = m.end_epoch, None
    m.kind = "upper_limit"
    with pytest.raises(ValueError, match="quiescent flux baseline"):
        compare()
    link.quiescent_baseline = False
    assert compare().lower_bound_at_ep_lower_endpoint == pytest.approx(8 / 2.4)
    ev.same_source_history.append(link)
    with pytest.raises(ValueError, match="one distinct measurement"):
        compare()


@pytest.mark.parametrize("label", ["LIN", "LINER"])
def test_liner_needs_independent_host_diagnostic_to_support_agn_origin(label):
    a = association(group("galaxy", label, "SIMBAD", redshift=0.1))
    reviewed = CounterpartReview(
        identifier="galaxy",
        association_evidence=proof("nuclear localization"),
        agn_event_diagnostics=[
            AgnEventDiagnostic(
                interpretation="supports_agn_origin",
                rationale="Contemporaneous nuclear activity.",
                source=proof("event diagnostic"),
            )
        ],
    )

    def nuclear():
        dossier = build_dossier(a, evidence=review(a, counterparts=[reviewed]))
        return next(h for h in dossier.hypotheses if h.name == "agn_activity")

    agn = nuclear()
    assert agn.host_agn_status == "not_established"
    assert agn.transient_agn_assessment == "insufficient_evidence"
    assert any("ionizing source unresolved" in reason for reason in agn.reasons)
    reviewed.agn_host_diagnostics.append(
        AgnHostDiagnostic(
            kind="radio",
            interpretation="supports_agn",
            rationale="Reviewed compact nuclear jet.",
            source=proof("radio diagnostic"),
        )
    )
    agn = nuclear()
    assert agn.host_agn_status == "supporting_evidence"
    assert agn.transient_agn_assessment == "supported"
