"""Feature extraction F00-F12 for Demo C from a candidate and its counterparts."""

from __future__ import annotations

import math
from collections.abc import Mapping

import astropy.units as u  # type: ignore[import-untyped]
from astropy.coordinates import SkyCoord  # type: ignore[import-untyped]

from ep_mcp.models.screening import (
    CounterpartEntry,
    CounterpartMatch,
    CrossmatchSummary,
    ScreeningCandidate,
    SimbadClassification,
)
from ep_mcp.services.rule_engine import FeatureMap, DemoCRules


def _norm(value: str) -> str:
    return " ".join(value.strip().casefold().split())


def _simbad_labels(simbad: SimbadClassification) -> set[str]:
    labels = {_norm(item) for item in simbad.classifications if item.strip()}
    if simbad.object_type and simbad.object_type.strip():
        labels.add(_norm(simbad.object_type))
    return labels


def _known_class(simbad: SimbadClassification, rules: DemoCRules) -> str:
    labels = _simbad_labels(simbad)
    config = rules.feature_config
    xrb = {_norm(item) for item in config.known_xrb_types}
    cv = {_norm(item) for item in config.known_cv_types}
    if labels & xrb:
        return "XRB"
    if labels & cv:
        return "CV"
    return "other"


def _is_agn(simbad: SimbadClassification, rules: DemoCRules) -> bool:
    agn = {_norm(item) for item in rules.feature_config.agn_types}
    return bool(_simbad_labels(simbad) & agn)


def _vsx_cv(entry: CounterpartEntry, rules: DemoCRules) -> bool | None:
    if entry.vsx is None or not entry.vsx.var_type:
        return None
    var_type = _norm(entry.vsx.var_type)
    types = {_norm(item) for item in rules.feature_config.vsx_cv_types}
    if var_type in types:
        return True
    return any(len(code) <= 4 and var_type.startswith(code) for code in types)


def _is_m_dwarf(entry: CounterpartEntry, rules: DemoCRules) -> bool | None:
    config = rules.feature_config
    if entry.lamost is not None and entry.lamost.spectype:
        stype = entry.lamost.spectype.strip().upper()
        prefixes = tuple(item.upper() for item in config.m_dwarf_spectral_prefixes)
        return stype.startswith(prefixes) if prefixes else False
    if entry.simbad is not None:
        labels = _simbad_labels(entry.simbad)
        m_types = {_norm(item) for item in config.m_dwarf_simbad_types}
        if labels:
            return bool(labels & m_types)
    return None


def _galactic_latitude_deg(ra_deg: float, dec_deg: float) -> float:
    coord = SkyCoord(ra_deg, dec_deg, unit=(u.deg, u.deg), frame="icrs")
    return float(coord.galactic.b.deg)


def _short_timescale(
    candidate: ScreeningCandidate, primary: CounterpartEntry | None
) -> bool | None:
    flags: list[bool] = []
    periods: list[float] = []
    if candidate.xray.flickering is not None:
        flags.append(candidate.xray.flickering)
    if candidate.xray.period_days is not None:
        periods.append(candidate.xray.period_days)
    if primary is not None and primary.lightcurve is not None:
        if primary.lightcurve.flickering is not None:
            flags.append(primary.lightcurve.flickering)
        if primary.lightcurve.period_days is not None:
            periods.append(primary.lightcurve.period_days)
    if not flags and not periods:
        return None
    if any(flags) or any(period < 1.0 for period in periods):
        return True
    return False


def build_features(
    candidate: ScreeningCandidate,
    summary: CrossmatchSummary,
    matches: list[CounterpartMatch],
    entries: Mapping[str, CounterpartEntry],
    primary: CounterpartEntry | None,
    rules: DemoCRules,
) -> tuple[FeatureMap, list[str]]:
    """Derive the F00-F12 feature map; absent values are omitted, never defaulted."""
    config = rules.feature_config
    features: FeatureMap = {}
    notes: list[str] = []

    def put(feature: str, key: str, value: object) -> None:
        if value is None:
            return
        if isinstance(value, bool):
            features.setdefault(feature, {})[key] = value
        elif isinstance(value, (int, float)):
            if math.isfinite(float(value)):
                features.setdefault(feature, {})[key] = value
        elif isinstance(value, str):
            features.setdefault(feature, {})[key] = value

    # F00: crossmatch context.
    has_counterpart = bool(matches)
    has_optical_or_ir = any(
        entries[match.entry_id].is_optical_or_ir
        for match in matches
        if match.entry_id in entries
    )
    if summary.p_chance is not None:
        put("F00", "p_chance", float(summary.p_chance))
    put("F00", "decision", summary.decision)
    if summary.decision == "confidence_undetermined":
        notes.append(
            "Localization confidence is undetermined (null): sigma, P_chance and P_id "
            "were not computed; F00 p_chance stays missing and no counterpart was matched."
        )
    if summary.decision == "density_unavailable":
        notes.append("Selection-matched local density is missing; the counterpart decision is unresolved.")
    else:
        put("F00", "has_counterpart", has_counterpart)
        put("F00", "has_optical_or_ir", has_optical_or_ir)
    if candidate.field.optical_limit_mag is not None:
        put("F00", "optical_limit_mag", candidate.field.optical_limit_mag)
        put(
            "F00",
            "deep_optical_limit",
            candidate.field.optical_limit_mag >= config.deep_optical_limit_mag,
        )

    # X-ray only features.
    put("F02", "hardness_ratio", candidate.xray.hardness_ratio)
    put("F03", "duration_ks", candidate.xray.duration_ks)
    short = _short_timescale(candidate, primary)
    put("F03", "short_timescale", short)
    put("F12", "ep_flare_hit", candidate.flare_hit)

    ebv = candidate.field.extinction_ebv
    if ebv is not None and ebv > config.color_disabled_ebv:
        notes.append(
            f"E(B-V)={ebv:.2f} exceeds {config.color_disabled_ebv:.1f}; "
            "Gaia colour criterion F04 is disabled (missing), not treated as negative."
        )

    if primary is None:
        return features, notes

    gaia = primary.gaia
    wise = primary.wise
    lamost = primary.lamost
    lc = primary.lightcurve
    history = primary.high_energy

    # F01: F_X / F_opt after extinction correction.
    if (
        candidate.xray.flux_erg_cm2_s is not None
        and candidate.xray.flux_erg_cm2_s > 0
        and gaia is not None
        and gaia.g_mag is not None
        and ebv is not None
    ):
        g_dered = gaia.g_mag - config.a_g_per_ebv * ebv
        exponent = -0.4 * g_dered
        if -300 < exponent < 300:
            flux_opt = config.optical_zero_flux_erg_cm2_s * (10.0**exponent)
            if flux_opt > 0:
                put("F01", "ratio", candidate.xray.flux_erg_cm2_s / flux_opt)
                put("F01", "g_dereddened", g_dered)
    elif ebv is None:
        notes.append(
            "E(B-V) missing: F01 (X-ray/optical ratio) and F04 (colour) not computed."
        )

    # F04: dereddened Gaia BP-RP.
    if (
        gaia is not None
        and gaia.bp_rp is not None
        and ebv is not None
        and ebv <= config.color_disabled_ebv
    ):
        put("F04", "bp_rp_dereddened", gaia.bp_rp - config.a_bprp_per_ebv * ebv)

    # F05: parallax distance and Galactic disk location.
    if (
        gaia is not None
        and gaia.parallax_mas is not None
        and gaia.parallax_mas > 0
        and gaia.parallax_error_mas is not None
        and gaia.parallax_error_mas > 0
        and gaia.parallax_mas / gaia.parallax_error_mas >= config.parallax_snr_min
    ):
        distance_kpc = 1.0 / gaia.parallax_mas
        latitude = _galactic_latitude_deg(primary.ra_deg, primary.dec_deg)
        height_kpc = distance_kpc * abs(math.sin(math.radians(latitude)))
        put("F05", "distance_kpc", distance_kpc)
        put(
            "F05",
            "in_disk",
            height_kpc <= config.disk_half_thickness_kpc,
        )
        put("F05", "galactic_height_kpc", height_kpc)

    # F06: AllWISE colour and morphology.
    if wise is not None:
        if wise.w1_mag is not None and wise.w2_mag is not None:
            put("F06", "w1_w2", wise.w1_mag - wise.w2_mag)
        put("F06", "w3_mag", wise.w3_mag)
        put("F06", "point_source", wise.point_source)

    # F07 / F08: LAMOST spectrum.
    if lamost is not None:
        put("F07", "ew_ha", lamost.ew_ha)
        put("F07", "ew_he1", lamost.ew_he1)
        put("F07", "ew_he2", lamost.ew_he2)
        put("F08", "spectype", lamost.spectype)
        continuum = lamost.continuum
        if continuum is None and lamost.spectype:
            head = lamost.spectype.strip().upper()[:1]
            continuum = (
                "late"
                if head in {"G", "K", "M", "C"}
                else "early"
                if head in {"O", "B", "A", "F"}
                else "unknown"
            )
        put("F08", "continuum", continuum)

    # F09: historical high-energy source.
    if history is not None:
        put("F09", "matched", history.detected)
        put("F09", "mission", history.mission)
        if (
            history.detected
            and history.flux_erg_cm2_s is not None
            and candidate.xray.flux_erg_cm2_s is not None
            and candidate.xray.flux_erg_cm2_s > 0
        ):
            put(
                "F09",
                "flux_ratio",
                history.flux_erg_cm2_s / candidate.xray.flux_erg_cm2_s,
            )

    # F10: historical optical variability.
    if lc is not None:
        put("F10", "amplitude_mag", lc.amplitude_mag)
        put("F10", "outburst_duration_days", lc.outburst_duration_days)
        put("F10", "n_outbursts", lc.n_outbursts)
        put("F10", "period_days", lc.period_days)
        put("F10", "flickering", lc.flickering)

    # F11: known classifications (SIMBAD drives S1/S2; VSX drives C05).
    if primary.simbad is not None:
        put("F11", "known_class", _known_class(primary.simbad, rules))
        put("F11", "agn", _is_agn(primary.simbad, rules))
    vsx_cv = _vsx_cv(primary, rules)
    if vsx_cv is not None:
        put("F11", "vsx_known_cv", vsx_cv)

    # F12: M-dwarf flare activity.
    put("F12", "m_dwarf", _is_m_dwarf(primary, rules))
    if lc is not None:
        put("F12", "n_flares", lc.n_flares)

    return features, notes
