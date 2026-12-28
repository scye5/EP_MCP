"""EP team discovery notices used to resolve otherwise unnamed WXT detections."""

from datetime import datetime

from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.observation import Observation
from ep_mcp.services.coordinates import separation_arcsec

# Discovery UTC, GCN localization in degrees, and the Team's discovery circular.
NOTICES = (
    ("EP240315a", "2024-03-15T20:10:44Z", 141.644, -9.547, 35931),
    ("EP240414a", "2024-04-14T09:50:12Z", 191.498, -9.695, 36091),
    ("EP241021a", "2024-10-21T05:07:56Z", 28.852, 5.957, 37834),
    ("EP241206a", "2024-12-06T16:34:47Z", 34.702, 38.914, 38457),
    ("EP240408a", "2024-04-08T17:56:30Z", 158.840, -35.749, 36053),
)


def notice_alias(observation: Observation) -> tuple[str, datetime, int] | None:
    """Find a unique nearby discovery notice, allowing for exposure start offsets."""
    loc, stamp = observation.localization, observation.timing.obs_time
    if stamp is None or loc.ra is None or loc.dec is None:
        return None
    center = EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000")
    matches = []
    for name, discovery, ra, dec, circular in NOTICES:
        epoch = datetime.fromisoformat(discovery)
        if abs((stamp - epoch).total_seconds()) > 6 * 3600:
            continue
        position = EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="FK5_J2000")
        if separation_arcsec(center, position) <= 210:
            matches.append((name, epoch, circular))
    return matches[0] if len(matches) == 1 else None
