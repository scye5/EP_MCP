"""Public alias matching and FITS target geometry."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ep_mcp.services.investigation import observation_event
from ep_mcp.services.published_ep import notice_alias
from ep_mcp.services.tdic_context import product_target


def target(ra=158.840, dec=-35.749, day=8):
    return SimpleNamespace(
        identity=SimpleNamespace(
            ep_name=None, wxt_name=None, src_name="internal-label"
        ),
        localization=SimpleNamespace(ra=ra, dec=dec),
        timing=SimpleNamespace(obs_time=datetime(2024, 4, day, 12, 25, tzinfo=UTC)),
    )


def test_notice_requires_position_and_time():
    match = notice_alias(target())
    assert match and match[0] == "EP240408a" and match[2] == 36053
    assert notice_alias(target(dec=35.749)) is None
    assert notice_alias(target(day=7)) is None
    query = observation_event(target(), fixture=False)
    assert query and query.archive_name() == '"EP240408a"' and query.window
    obs = target()
    obs.identity.ep_name = "EP240408A"
    assert observation_event(obs, fixture=False).name == "EP240408a"


def test_fits_native_label_and_multiple_offsets():
    result = product_target(
        {
            "primary_target": {"OBJECT": "raw-name"},
            "header": {
                "RA_OBJ": 34.7, "DEC_OBJ": 38.91, "RADECSYS": "FK5", "EQUINOX": 2000,
            },
        },
        [
            ({"fxt_so_id": 1, "ra": 34.7, "dec": 38.91}, "cone"),
            ({"fxt_so_id": 2, "ra": 34.7, "dec": 38.92}, "source"),
        ],
    )
    assert result.object_name == "raw-name"
    assert result.fits_frame == "FK5"
    assert result.catalogue_offsets_arcsec == pytest.approx({"1": 0, "2": 36})
    assert result.catalogue_evidence_ids == {"1": ["cone"], "2": ["source"]}
    assert result.extraction_id is None and result.fit_id is None
    assert result.scope == "fits_target_position_only"


def test_fits_target_preserves_coordinates_without_assuming_equinox():
    result = product_target(
        {"header": {"RA_OBJ": 34.7, "DEC_OBJ": 38.91, "RADECSYS": "FK5"}},
        [({"fxt_so_id": 1, "ra": 34.7, "dec": 38.91}, "cone")],
    )
    assert result.position == [34.7, 38.91]
    assert result.fits_equinox is None
    assert result.catalogue_offsets_arcsec == {}
