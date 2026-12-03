"""Synthetic archive replay data for the bundled EP example at (2°, −4°)."""

from datetime import UTC, datetime

from ep_mcp.models import EnergyBand, Epoch, Localization, Provenance
from ep_mcp.models.archive import (
    Cone,
    Counterpart,
    EquatorialPosition,
    EventRecord,
    NativeQuantity,
    ObservationCoverage,
    TimeWindow,
    XRayMeasurement,
)
from ep_mcp.services.coordinates import radius_in, separation_arcsec, transform

CENTER = transform(
    EquatorialPosition(ra_deg=2, dec_deg=-4, frame="FK5_J2000"), "ICRS"
)
SUBMITTED = datetime(2000, 1, 1, 1, tzinfo=UTC)
HISTORICAL = Epoch(value="1999-01-01T00:00:00", format="isot", scale="utc")


def _source(provider: str, record: str) -> Provenance:
    return Provenance(
        evidence_id=f"synthetic:{provider}:{record}",
        provider=provider,
        record_id=record,
        release="synthetic-v1",
        retrieved_at=SUBMITTED,
        field_locator="bundled archive fixture",
        extraction_method="synthetic MCP replay",
    )


def _localization(position: EquatorialPosition) -> Localization:
    return Localization(
        ra_deg=position.ra_deg, dec_deg=position.dec_deg, original={"synthetic": True}
    )


def _inside(cone: Cone, position: EquatorialPosition) -> bool:
    return separation_arcsec(cone.center, position) <= radius_in(cone, "arcsec")


def catalogue(region: Cone) -> list[Counterpart]:
    if not _inside(region, CENTER):
        return []
    return [
        Counterpart(
            name="Synthetic Star A",
            object_type="Star",
            localization=_localization(CENTER),
            provenance=[_source("SIMBAD", "synthetic-star-a")],
            original={"synthetic": True},
        )
    ]


def survey(region: Cone) -> list[XRayMeasurement]:
    if not _inside(region, CENTER):
        return []
    return [
        XRayMeasurement(
            kind="detection",
            quantity="count_rate",
            measurement=NativeQuantity(value=0.2, unit="count/s"),
            mission="ROSAT",
            observation_id="synthetic-survey-detection",
            epoch=HISTORICAL,
            position=_localization(CENTER),
            provenance=[_source("ROSAT", "synthetic-survey-detection")],
            original={"synthetic": True},
        )
    ]


def history(
    provider: str, release: str, position: EquatorialPosition
) -> list[XRayMeasurement]:
    if separation_arcsec(position, CENTER) > 0.01:
        return []
    mission = "ROSAT" if release == "RosatSurvey" else "eROSITA"
    record = f"synthetic-{release}-limit"
    return [
        XRayMeasurement(
            kind="upper_limit",
            quantity="energy_flux",
            measurement=NativeQuantity(value=1e-13, unit="erg cm^-2 s^-1"),
            mission=mission,
            observation_id=record,
            epoch=HISTORICAL,
            position=_localization(CENTER),
            band=EnergyBand(low_kev=0.2, high_kev=2),
            confidence_convention="synthetic example; confidence unspecified",
            provenance=[_source(provider, record)],
            original={"synthetic": True, "archive_mission": release},
        )
    ]


def coverage(region: Cone) -> list[ObservationCoverage]:
    if not _inside(region, CENTER):
        return []
    return [
        ObservationCoverage(
            observation_id="synthetic-rosmaster-pointing",
            provenance=[_source("ROSAT", "synthetic-rosmaster-pointing")],
            original={"synthetic": True},
        )
    ]


def events(name: str | None, window: TimeWindow | None) -> list[EventRecord]:
    if (
        name
        and name.casefold() != "sim-001"
        or window
        and not window.start <= SUBMITTED <= window.end
    ):
        return []
    return [
        EventRecord(
            name="SIM-001 synthetic circular",
            event_type="GCN Circular",
            qualification="Synthetic submission-time context; physical event epoch unresolved",
            provenance=[_source("GCN Circulars", "synthetic-circular-1")],
            original={"synthetic": True, "submitted_utc": SUBMITTED.isoformat()},
        )
    ]
