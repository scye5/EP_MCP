import asyncio

from astropy.table import MaskedColumn, Table

from ep_mcp.adapters.epsa import COLUMNS, EPSAHTTPError, EPSAProvider, TABLE

OBS_ID = "06800000197"


def synthetic_products(count=1):
    data = Table(
        rows=[
            (
                OBS_ID,
                "FXT",
                "Test O'Brien%_",
                2.0,
                -4.0,
                61000.0,
                61000.1,
                "lc",
                3,
                f"synthetic_{idx:03}.fits",
                "https://emds.esac.esa.int/service/data",
            )
            for idx in range(count)
        ],
        names=COLUMNS,
    )
    data["s_ra"].unit = "deg"
    data["t_min"].unit = "d"
    return data


def test_epsa_projects_masked_table_and_pages_by_exact_target_name():
    data = synthetic_products(10)
    data.replace_column("t_max", MaskedColumn(data["t_max"], mask=[True] * len(data)))
    data["access_url"][1] = "https://example.invalid/unverified"

    def tap(adql, maxrec, timeout):
        assert f"FROM {TABLE}" in adql
        assert "UPPER(target_name) = 'TEST O''BRIEN%_'" in adql
        assert adql.endswith("ORDER BY obs_id, filename")
        assert maxrec == 10 and timeout == 2
        return data, False

    result = asyncio.run(
        EPSAProvider(2, 1, tap=tap, synthetic=True).search(
            target_name="test O'Brien%_", offset=1, limit=8
        )
    )
    assert result.status == "partial" and result.truncated
    assert result.next_offset == 9 and len(result.items) == 8
    assert result.synthetic
    assert result.units == {"s_ra": "deg", "t_min": "d"}
    first = result.items[0]
    assert first.obs_id == OBS_ID and first.filename == "synthetic_001.fits"
    assert first.calib_level == 3 and first.t_min == 61000.0 and first.t_max is None
    assert first.access_url is None
    assert result.items[1].access_url == "https://emds.esac.esa.int/service/data"
    assert result.provenance is not None and result.provenance.field_locator == TABLE


def test_epsa_distinguishes_empty_overflow_invalid_response_and_failure():
    data = synthetic_products()

    async def run():
        def failed(*_):
            raise OSError("untrusted upstream error body")

        def busy(*_):
            raise EPSAHTTPError(503)

        for tap, obs_id, status in (
            (lambda *_: (data[:0], False), OBS_ID, "empty"),
            (lambda *_: (data, True), OBS_ID, "partial"),
            (lambda *_: (data["obs_id", "filename"], False), OBS_ID, "unavailable"),
            (lambda *_: (data, False), "00000000001", "unavailable"),
            (failed, OBS_ID, "unavailable"),
        ):
            provider = EPSAProvider(2, 1, tap=tap, synthetic=True)
            result = await provider.search(obs_id=obs_id)
            assert result.status == status
            assert result.provenance is not None
            assert "untrusted upstream error body" not in result.model_dump_json()
        invalid = await EPSAProvider(2, 1, tap=failed).search(obs_id=OBS_ID, offset=101)
        assert invalid.status == "invalid_input" and invalid.provenance is None
        unavailable = await EPSAProvider(2, 1, tap=busy).search(obs_id=OBS_ID)
        assert unavailable.status == "unavailable"
        assert unavailable.detail == "ESA EPSA returned HTTP 503."

    asyncio.run(run())
