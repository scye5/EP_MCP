"""Data contracts for Demo C: multi-band screening of EP Galactic transients."""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, JsonValue, model_validator

from ep_mcp.models import Positive, Probability, Record, Text, canonical_record_json

Fraction = Annotated[float, Field(ge=0, le=1)]

Nonnegative = Annotated[float, Field(ge=0)]
GAIA_DENSITY_G_LIMIT = 20.0
GAIA_DENSITY_AREA_DEG2 = 0.25

Label = Literal[
    "XRB-like",
    "CV-like",
    "ambiguous-type",
    "insufficient",
    "known-XRB",
    "known-CV",
    "excluded-AGN",
    "excluded-flare",
]
Tier = Literal[
    "high_priority",
    "candidate",
    "evidence_limited",
    "insufficient",
    "ambiguous",
    "known",
    "excluded",
]
CrossmatchDecision = Literal[
    "reliable_unique",
    "ambiguous",
    "no_counterpart",
    "p_chance_too_high",
    "confidence_undetermined",
    "density_unavailable",
]
RecommendedAction = Literal[
    "follow_up_now",
    "wait_for_more_data",
    "obtain_missing_data",
    "review_known_source",
    "exclude",
]


class ScreeningLocalization(Record):
    """WXT localization with an explicit containment convention.

    The project-wide WXT radius convention is 210 arcsec (3.5 arcmin). Every
    dataset or alert record must state the containment probability attached to
    its radius. ``confidence=None`` means undetermined: the source supplies an
    error radius without a stated confidence level (for example the EP
    data-centre WXT source-table ``pos_err`` column, in arcmin), and no default
    probability may be substituted for it.
    """

    ra_deg: Annotated[float, Field(ge=0, lt=360)]
    dec_deg: Annotated[float, Field(ge=-90, le=90)]
    frame: Literal["ICRS", "FK5_J2000"] = "ICRS"
    radius_arcsec: Positive
    confidence: Probability | None = Field(
        default=None,
        description="Containment probability of radius_arcsec; null means undetermined.",
    )
    error_kind: Literal["stat+sys", "stat", "systematic", "unknown"] = "unknown"


class XRayProperties(Record):
    """EP X-ray observables used by features F01-F03."""

    instrument: Literal["WXT"] | None = "WXT"
    flux_erg_cm2_s: Nonnegative | None = None
    flux_error_erg_cm2_s: Nonnegative | None = None
    hardness_ratio: float | None = Field(
        default=None,
        description="(2-4 keV) / (0.5-2 keV) count-rate or flux ratio.",
    )
    duration_ks: Nonnegative | None = None
    flickering: bool | None = None
    period_days: Positive | None = None
    band_low_kev: Positive = 0.5
    band_high_kev: Positive = 4.0

    @model_validator(mode="after")
    def ordered_band(self) -> Self:
        if self.band_high_kev <= self.band_low_kev:
            raise ValueError("X-ray band upper edge must exceed the lower edge")
        return self


class GaiaMeasurement(Record):
    g_mag: float | None = None
    bp_rp: float | None = None
    parallax_mas: float | None = None
    parallax_error_mas: Nonnegative | None = None
    ruwe: Nonnegative | None = None
    ref_epoch_jyear: float | None = None
    ra_error_mas: Nonnegative | None = None
    dec_error_mas: Nonnegative | None = None


class WiseMeasurement(Record):
    w1_mag: float | None = None
    w2_mag: float | None = None
    w3_mag: float | None = None
    w4_mag: float | None = None
    point_source: bool | None = None
    cc_flags: str | None = None


class LamostMeasurement(Record):
    spectype: str | None = None
    continuum: Literal["late", "early", "unknown"] | None = None
    ew_ha: float | None = None
    ew_he1: float | None = Field(default=None, description="He I 4471 EW in angstrom.")
    ew_he2: float | None = Field(default=None, description="He II 4686 EW in angstrom.")
    snr: Nonnegative | None = None
    radial_velocity_km_s: float | None = None


class SimbadClassification(Record):
    main_id: str | None = None
    object_type: str | None = None
    classifications: list[str] = Field(default_factory=list)
    reference_count: Nonnegative | None = None


class VsxClassification(Record):
    name: str | None = None
    var_type: str | None = None


class LightCurveSummary(Record):
    source: Text
    amplitude_mag: Nonnegative | None = None
    outburst_duration_days: Nonnegative | None = None
    n_outbursts: Annotated[int, Field(ge=0)] | None = None
    period_days: Positive | None = None
    flickering: bool | None = None
    n_flares: Annotated[int, Field(ge=0)] | None = None


class HighEnergyHistory(Record):
    detected: bool
    flux_erg_cm2_s: Nonnegative | None = None
    mission: str | None = None
    band_low_kev: Positive | None = None
    band_high_kev: Positive | None = None


class CounterpartEntry(Record):
    """One physical multi-band counterpart assembled from archive queries."""

    entry_id: Text
    catalog: Text
    catalog_id: Text
    ra_deg: Annotated[float, Field(ge=0, lt=360)]
    dec_deg: Annotated[float, Field(ge=-90, le=90)]
    pos_error_arcsec: Nonnegative | None = 0.0
    gaia: GaiaMeasurement | None = None
    wise: WiseMeasurement | None = None
    lamost: LamostMeasurement | None = None
    simbad: SimbadClassification | None = None
    vsx: VsxClassification | None = None
    lightcurve: LightCurveSummary | None = None
    high_energy: HighEnergyHistory | None = None

    @property
    def is_optical_or_ir(self) -> bool:
        return self.gaia is not None or self.wise is not None


class FieldContext(Record):
    """Local background density and extinction context for one candidate."""

    local_density_per_deg2: Nonnegative | None = Field(
        default=None,
        description=(
            "Measured local source density n(<= m_lim) in deg^-2; null when the dataset "
            "does not supply one. Probabilistic matching requires a measured density."
        ),
    )
    density_magnitude_limit: float = GAIA_DENSITY_G_LIMIT
    density_area_deg2: Positive = GAIA_DENSITY_AREA_DEG2
    extinction_ebv: Nonnegative | None = None
    optical_limit_mag: float | None = Field(
        default=None,
        description="Deepest available optical (Gaia G) limiting magnitude at the candidate position.",
    )


class ScreeningCandidate(Record):
    candidate_id: Text
    name: str | None = None
    aliases: list[str] = Field(default_factory=list)
    trigger_time: AwareDatetime | None = None
    localization: ScreeningLocalization
    xray: XRayProperties = Field(default_factory=XRayProperties)
    field: FieldContext
    flare_hit: bool | None = None
    counterparts: list[CounterpartEntry] = Field(default_factory=list)

    def base_localization(self) -> tuple[ScreeningLocalization, Literal["WXT"]]:
        """Return the WXT alert localization used as the matching base."""
        return self.localization, "WXT"


Category = Literal[
    "known_xrb",
    "known_cv",
    "negative_agn",
    "negative_flare",
    "negative_grb",
    "boundary",
    "robustness",
]


class GroundTruth(Record):
    category: Category
    expected_label: Label
    expected_tier: Tier | None = None
    expected_counterpart_entry_id: str | None = None
    robustness_group: str | None = None
    should_be_type_label: bool = False
    note: Text = ""


class EvaluationCase(Record):
    candidate: ScreeningCandidate
    evaluation: GroundTruth


class ScreeningDataset(Record):
    dataset_id: Text
    version: Text
    synthetic: bool
    description: Text
    provenance: Text
    cases: list[EvaluationCase]


class EvidenceRecord(Record):
    """One decision input, traceable to a feature, threshold and data source."""

    rule_id: Text
    feature: Text
    feature_name: Text
    value: JsonValue | None = None
    unit: str | None = None
    threshold: str | None = None
    verdict: Literal["+", "-"] = "+"
    weight: float
    rationale: Text
    source: Text
    retrieved_at: AwareDatetime | None = None


class MissingRecord(Record):
    feature: Text
    feature_name: Text
    fields: list[str]
    rules: list[str]
    detail: Text


class CounterpartMatch(Record):
    entry_id: Text
    catalog: Text
    catalog_id: Text
    separation_arcsec: Nonnegative
    sigma_cat_arcsec: Nonnegative
    sigma_total_arcsec: Positive
    match_radius_arcsec: Positive
    p_chance: Fraction
    magnitude: float | None = None
    likelihood_ratio: float | None = None
    p_id: Fraction | None = None


class CrossmatchSummary(Record):
    base_source: Literal["WXT"]
    base_localization: ScreeningLocalization
    sigma_sys_arcsec: Nonnegative
    local_density_per_deg2: Nonnegative | None = None
    n_within_radius: Annotated[int, Field(ge=0)] | None
    decision: CrossmatchDecision
    sigma_ep_arcsec: Positive | None = None
    match_radius_arcsec: Positive | None = None
    p_chance: Fraction | None = None
    p_id_best: Fraction | None = None
    entry_id_best: Text | None = None
    assumptions: list[str] = Field(default_factory=list)


class Verdict(Record):
    label: Label
    tier: Tier
    score: float | None = None
    completeness: Fraction | None = None
    score_xrb: float | None = None
    score_cv: float | None = None
    completeness_xrb: Fraction | None = None
    completeness_cv: Fraction | None = None
    rank_score: float | None = None
    rank: Annotated[int, Field(ge=1)] | None = None
    scientific_value: Fraction | None = None
    counterpart_ambiguous: bool = False
    matched_entry_id: Text | None = None
    recommended_action: RecommendedAction
    reasons: list[str] = Field(default_factory=list)
    hard_rule_id: Text | None = None


class ScreeningDossier(Record):
    methodology: Literal["demo-c-v1"] = "demo-c-v1"
    rules_version: Text
    synthetic: bool
    candidate: ScreeningCandidate
    crossmatch: CrossmatchSummary
    matches: list[CounterpartMatch]
    selected_entry_ids: list[str]
    features: dict[str, dict[str, JsonValue]]
    evidence: list[EvidenceRecord]
    missing: list[MissingRecord]
    verdict: Verdict
    limitations: list[str]


class RankingRow(Record):
    rank: Annotated[int, Field(ge=1)]
    candidate_id: Text
    name: str | None = None
    label: Label
    tier: Tier
    score: float | None = None
    completeness: Fraction | None = None
    rank_score: float | None = None
    key_evidence: list[str]
    reverse_evidence: list[str]
    missing_count: Annotated[int, Field(ge=0)]
    recommended_action: RecommendedAction
    counterpart_ambiguous: bool = False
    matched_entry_id: Text | None = None


class ScreeningReport(Record):
    methodology: Literal["demo-c-v1"] = "demo-c-v1"
    rules_version: Text
    dataset_id: Text
    synthetic: bool
    total_candidates: Annotated[int, Field(ge=0)]
    returned: Annotated[int, Field(ge=0)]
    label_counts: dict[str, int] = Field(default_factory=dict)
    rows: list[RankingRow]
    warnings: list[str] = Field(default_factory=list)


class ScreeningResult(Record):
    """Full run retained in the result store behind the inline report."""

    report: ScreeningReport
    dossiers: list[ScreeningDossier]

    def canonical_json(self) -> str:
        """Serialize the full run deterministically for the result store."""
        return canonical_record_json(self)
