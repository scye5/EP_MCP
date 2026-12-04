"""Independent astrometric checks, including a published Gaia DR3 row replay."""

import gzip
import hashlib
import json
import math

import erfa  # type: ignore[import-untyped]
import numpy as np

from ep_mcp.adapters.gaia import _item
from ep_mcp.models import Provenance
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.services.association import AssociationResult, _estimate

from .cases import DIRECTORY, STAMP


def vector(pos: EquatorialPosition) -> tuple[float, float, float]:
    ra, dec = math.radians(pos.ra_deg), math.radians(pos.dec_deg)
    return (math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec))


def independent_separation(
    first: EquatorialPosition, second: EquatorialPosition
) -> float:
    """Evaluate the angle using a Cartesian chord, with both directions in ICRS."""
    if first.frame != "ICRS" or second.frame != "ICRS":
        raise ValueError("independent separation requires ICRS vectors")
    a, b = vector(first), vector(second)
    chord = math.dist(a, b)
    return math.degrees(2 * math.asin(min(1.0, chord / 2))) * 3600


def independent_motion(
    pos: EquatorialPosition, east: float, north: float, years: float
) -> EquatorialPosition:
    """Use a Cartesian constant transverse velocity vector in Gaia's convention."""
    ra, dec = math.radians(pos.ra_deg), math.radians(pos.dec_deg)
    e = (-math.sin(ra), math.cos(ra), 0.0)
    n = (-math.sin(dec) * math.cos(ra), -math.sin(dec) * math.sin(ra), math.cos(dec))
    factor = math.radians(years / 3_600_000)
    x, y, z = tuple(
        v + factor * (east * i + north * j)
        for v, i, j in zip(vector(pos), e, n, strict=True)
    )
    return EquatorialPosition(
        ra_deg=math.degrees(math.atan2(y, x)) % 360,
        dec_deg=math.degrees(math.atan2(z, math.hypot(x, y))),
        frame="ICRS",
    )


def audit_astrometry(result: AssociationResult) -> dict[str, float | int | None]:
    assert result.region is not None
    ra = result.observation.localization.ra
    dec = result.observation.localization.dec
    assert ra is not None and dec is not None
    native = EquatorialPosition(ra_deg=ra, dec_deg=dec, frame=result.search.frame)
    frame_residual = None
    if native.frame == "FK5_J2000":
        rotation, _ = erfa.fk5hip()
        x, y, z = rotation @ np.array(vector(native))
        rotated = EquatorialPosition(
            ra_deg=math.degrees(math.atan2(y, x)) % 360,
            dec_deg=math.degrees(math.atan2(z, math.hypot(x, y))),
            frame="ICRS",
        )
        frame_residual = independent_separation(result.region.center, rotated)
    angular = []
    motion = []
    for alternative in result.alternatives:
        for row in alternative.measurements:
            if row.icrs is None or row.separation_arcsec is None:
                continue
            angular.append(
                abs(
                    independent_separation(result.region.center, row.icrs)
                    - row.separation_arcsec
                )
            )
            loc = row.source.localization
            if loc is None or row.propagated_to_tcb_jyear is None:
                continue
            data = row.source.original
            pmra, pmdec, ref = (
                data.get("pmra"),
                data.get("pmdec"),
                data.get("ref_epoch"),
            )
            if (
                isinstance(pmra, (float, int))
                and isinstance(pmdec, (float, int))
                and isinstance(ref, (float, int))
            ):
                start = EquatorialPosition(
                    ra_deg=loc.ra_deg, dec_deg=loc.dec_deg, frame="ICRS"
                )
                expected = independent_motion(
                    start, pmra, pmdec, row.propagated_to_tcb_jyear - ref
                )
                motion.append(independent_separation(expected, row.icrs))
    return {
        "fk5_icrs_residual_arcsec": frame_residual,
        "separation_comparisons": len(angular),
        "max_separation_residual_arcsec": max(angular, default=None),
        "gaia_motion_comparisons": len(motion),
        "max_gaia_motion_residual_arcsec": max(motion, default=None),
    }


GAIA_COLUMNS = {
    "Source": "source_id",
    "RA_ICRS": "ra",
    "DE_ICRS": "dec",
    "pmRA": "pmra",
    "pmDE": "pmdec",
    "e_RA_ICRS": "ra_error",
    "e_DE_ICRS": "dec_error",
    "e_pmRA": "pmra_error",
    "e_pmDE": "pmdec_error",
    "RADEcor": "ra_dec_corr",
    "RApmRAcor": "ra_pmra_corr",
    "RApmDEcor": "ra_pmdec_corr",
    "DEpmRAcor": "dec_pmra_corr",
    "DEpmDEcor": "dec_pmdec_corr",
    "pmRApmDEcor": "pmra_pmdec_corr",
}


def published_gaia_check(result: AssociationResult) -> dict[str, object]:
    """Exercise position and covariance propagation without filling a missing live cone."""
    table = gzip.decompress((DIRECTORY / "gaia-ep241109a.tsv.gz").read_bytes())
    lines = [
        line
        for line in table.decode().splitlines()
        if line and not line.startswith("#")
    ]
    native = dict(zip(lines[0].split("\t"), lines[3].split("\t"), strict=True))
    fields: dict[str, str | None] = {
        label: native[column].strip() for column, label in GAIA_COLUMNS.items()
    }
    fields.update(ref_epoch="2016.0", best_class_name=None)
    source_id = native["Source"]
    assert source_id == "2534635509050352256"
    digest = hashlib.sha256(table).hexdigest()
    source_url = next(
        line.split("\t")[1].removeprefix("request=")
        for line in table.decode().splitlines()
        if line.startswith("#INFO\trequest=")
    )
    evidence = Provenance(
        evidence_id=f"sha256:{digest}",
        provider="Gaia",
        release="DR3",
        record_id=source_id,
        retrieved_at=STAMP.replace(hour=12, minute=3, second=35),
        response_sha256=digest,
        source_url=source_url,
        field_locator=f"Source={source_id}",
        extraction_method="Published VizieR Gaia DR3 TSV",
    )
    row = _item(fields, evidence, None, None)
    assert result.region is not None and result.epoch_tcb_jyear is not None
    center, epoch = result.region.center, result.epoch_tcb_jyear
    estimate = _estimate(row, center, epoch, None, None)
    assert (
        estimate.icrs is not None and estimate.catalogue_covariance_arcsec2 is not None
    )
    start = EquatorialPosition(
        ra_deg=float(native["RA_ICRS"]), dec_deg=float(native["DE_ICRS"]), frame="ICRS"
    )
    east, north = float(native["pmRA"]), float(native["pmDE"])
    dt = epoch - 2016
    expected = independent_motion(start, east, north, dt)
    errors = (
        np.array(
            [
                float(native[name])
                for name in ("e_RA_ICRS", "e_DE_ICRS", "e_pmRA", "e_pmDE")
            ]
        )
        / 1000
    )
    correlation = np.eye(4)
    for i, j, column in (
        (0, 1, "RADEcor"),
        (0, 2, "RApmRAcor"),
        (0, 3, "RApmDEcor"),
        (1, 2, "DEpmRAcor"),
        (1, 3, "DEpmDEcor"),
        (2, 3, "pmRApmDEcor"),
    ):
        correlation[i, j] = correlation[j, i] = float(native[column])
    jacobian = np.array([[1, 0, dt, 0], [0, 1, 0, dt]])
    covariance = jacobian @ (np.outer(errors, errors) * correlation) @ jacobian.T
    components = [
        float(covariance[0, 0]),
        float(covariance[0, 1]),
        float(covariance[1, 1]),
    ]
    cds_bytes = (DIRECTORY / "simbad-ep241109a-astrometry.json").read_bytes()
    (cds,) = json.loads(cds_bytes)["data"]
    assert cds[0] == f"Gaia DR3 {source_id}"
    cds_j2000 = EquatorialPosition(ra_deg=cds[1], dec_deg=cds[2], frame="ICRS")
    return {
        "case_id": "ep241109a",
        "source_id": source_id,
        "scope": "published-record astrometric audit only; excluded from live cone metrics",
        "native_sha256": digest,
        "native_source_url": source_url,
        "simbad_j2000_sha256": hashlib.sha256(cds_bytes).hexdigest(),
        "simbad_j2000_reference_bibcode": cds[5],
        "reference_tcb_jyear": 2016.0,
        "target_tcb_jyear": epoch,
        "native_to_epoch_shift_arcsec": independent_separation(start, estimate.icrs),
        "native_fxt_separation_arcsec": independent_separation(start, center),
        "propagated_fxt_separation_arcsec": estimate.separation_arcsec,
        "cartesian_model_residual_arcsec": independent_separation(
            expected, estimate.icrs
        ),
        "simbad_j2000_projection_residual_arcsec": independent_separation(
            independent_motion(start, east, north, -16),
            cds_j2000,
        ),
        "covariance_arcsec2": estimate.catalogue_covariance_arcsec2,
        "max_covariance_residual_arcsec2": max(
            abs(a - b)
            for a, b in zip(
                estimate.catalogue_covariance_arcsec2, components, strict=True
            )
        ),
    }
