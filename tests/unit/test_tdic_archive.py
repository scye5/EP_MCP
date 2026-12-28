"""Synthetic contract tests. These tables are not scientific acceptance data."""

import asyncio
import io

import httpx
import pytest
from astropy.io import fits
from pydantic import SecretStr, ValidationError

from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AUTH_PATH, AuthenticatedTDIC, LiveEPError
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.tdic import FirstObservation, ProcessedProduct, TAHistory, WXTHistory

SELECT = dict(instrument="FXT", obs_id="00000000001", detnam="FXTB", version="09")


def provider(handle, role):
    def respond(req):
        if req.url.path == AUTH_PATH:
            return httpx.Response(
                200,
                json={"authenticated": True, "user": {"id": 1, "permissions": [role]}},
            )
        return (
            httpx.Response(200, json=handle(req))
            if not req.url.path.endswith("/content")
            else handle(req)
        )

    return AuthenticatedTDIC(
        SecretStr("synthetic-token"),
        permissions=(role,),
        denial_message="denied",
        policy=HttpPolicy(interval_seconds=0),
        transport=httpx.MockTransport(respond),
    )


def test_history():
    def handle(req):
        if req.url.path.endswith("/so/7/ta_records"):
            return [
                {
                    "id": 3,
                    "ta": {"email": "private"},
                    "comments": "private",
                    "ref_flux": 0,
                }
            ]
        if req.url.path.endswith("/source/8/get_first_obs_date"):
            return {"first_obs_date": None}
        assert req.url.path.endswith("/wxt_source_observations")
        assert req.url.params["obs_time_before"] == "2024-01-01T00:00:00+00:00"
        assert req.url.params["radius"] == "210.0"
        return {
            "count": 1,
            "data": [{"so_id": 3, "flux": 0, "source": {"name": "private"}}],
        }

    async def run():
        async with provider(handle, "TA_TOOLS") as p:
            ta = await read_processed(p, TAHistory(so_id=7))
            assert ta.native["data"] == [{"id": 3, "ref_flux": 0}]
            first = await read_processed(p, FirstObservation(source_id=8))
            assert first.native["data"] is None
            h = await read_processed(
                p,
                WXTHistory(
                    ra=1,
                    dec=2,
                    radius_arcsec=210,
                    obs_time_before="2024-01-01T08:00:00+08:00",
                ),
            )
            assert h.native["data"] == [{"so_id": 3, "flux": 0}]
        async with provider(handle, "WXT_ACCESS") as p:
            with pytest.raises(LiveEPError):
                await read_processed(p, TAHistory(so_id=7))

    asyncio.run(run())


@pytest.mark.parametrize(
    "typ,axis,value", [("PHA", "CHANNEL", "COUNTS"), ("LC", "TIME", "RATE")]
)
def test_archive(typ, axis, value):
    hdu = fits.BinTableHDU.from_columns(
        [
            fits.Column(name=axis, format="J", array=[1, 2, 3]),
            fits.Column(name=value, format="E", array=[1, 0, float("nan")], unit="ct"),
        ]
    )
    hdu.header["DETNAM"] = "FXTB"
    buf = io.BytesIO()
    hdu.writeto(buf)
    item = dict(
        **SELECT,
        level=3,
        product_type=typ,
        product_id="test",
        content_url="/ep/api/science/products/test/content",
        filename="test.fits",
        mime_type="application/fits",
        size_bytes=len(buf.getvalue()),
    )
    calls = []

    def handle(req):
        if req.url.path.endswith("/content"):
            calls.append(req.url.path)
            return httpx.Response(
                200,
                content=buf.getvalue(),
                headers={"content-type": "application/fits"},
            )
        assert "offset" not in req.url.params and req.url.params["level"] == "3"
        return {
            "items": [item],
            "page": {"returned_count": 1, "has_more": False},
            "result_complete": True,
            "access_scope": "authorized",
        }

    async def run():
        async with provider(handle, "FXT_ACCESS") as p:
            q = ProcessedProduct(**SELECT, product_type=typ, offset=1, limit=1)
            assert (await read_processed(p, q)).native["data"]
            with pytest.raises(LiveEPError):
                await read_processed(p, q.model_copy(update={"product_id": "other"}))
            assert not calls
            q.product_id = "test"
            result = await read_processed(p, q)
            table = result.native["table"]
            assert result.content_provenance.response_sha256
            assert table["next_offset"] == 2 and table["rows"] == [{axis: 2, value: 0}]
            assert table["units"][value] == "ct"
            q.offset = 2
            assert (await read_processed(p, q)).native["table"]["rows"][0][
                value
            ] is None
            item["checksum"] = "0" * 32
            with pytest.raises(LiveEPError):
                await read_processed(p, q)
            item["version"] = "01"
            with pytest.raises(LiveEPError):
                await read_processed(p, q)
            assert len(calls) == 3

    asyncio.run(run())
    with pytest.raises(ValidationError):
        ProcessedProduct(**SELECT, product_type="EVT", level=1)


def test_resolver_and_metadata_project_only_documented_fields():
    from ep_mcp.models.tdic import ProductMetadataQuery, ResolveTarget

    item = dict(
        **SELECT,
        level=3,
        product_type="RMF",
        product_id="signed",
        content_url="/ep/api/science/products/signed/content",
        filename="test.rmf",
        mime_type="application/fits",
        archive_version="release",
        server_path="private",
    )

    def handle(req):
        if req.url.path == "/ep/data/nss/solve":
            name = req.url.params["obj"]
            return dict(
                obj=name,
                ra=5.0,
                dec=-11.0,
                id=42 if name == "source" else None,
                resolver_type=None if name == "source" else "proposal_target",
                private="hidden",
            )
        assert req.url.path == "/ep/api/science/products/signed"
        return item

    async def run():
        async with provider(handle, "FXT_ACCESS") as p:
            source = (await read_processed(p, ResolveTarget(name="source"))).native[
                "data"
            ][0]
            assert source["kind"] == "tdic_source" and source["source_id"] == 42
            assert source["coordinate_frame"] is None
            proposal = (await read_processed(p, ResolveTarget(name="pending"))).native[
                "data"
            ][0]
            assert (
                proposal["kind"] == "proposal_target" and proposal["source_id"] is None
            )
            assert "private" not in proposal
            meta = await read_processed(p, ProductMetadataQuery(product_id="signed"))
            assert meta.native["data"][0]["version"] == "09"
            assert meta.provenance.revision == "release"
            assert "server_path" not in meta.native["data"][0]
            item["content_url"] = "https://example.org/file"
            with pytest.raises(LiveEPError, match="conflicts"):
                await read_processed(p, ProductMetadataQuery(product_id="signed"))

    asyncio.run(run())

    for value in ("..", "https://example.org/product"):
        with pytest.raises(ValidationError):
            ProductMetadataQuery(product_id=value)


@pytest.mark.parametrize("product", ["ARF", "RMF"])
def test_response_energy_axes_keep_distinct_bounds(product):
    from ep_mcp.services.tdic_response import response_summary

    def axis(name, low_name, high_name, lower, upper):
        hdu = fits.BinTableHDU.from_columns(
            [
                fits.Column(name=low_name, format="D", unit="keV", array=lower),
                fits.Column(name=high_name, format="D", unit="keV", array=upper),
            ],
            name=name,
        )
        hdu.header["INSTRUME"] = "FXT"
        hdu.header["DETNAM"] = "B"
        return hdu

    energy = axis(
        "MATRIX" if product == "RMF" else "SPECRESP",
        "ENERG_LO",
        "ENERG_HI",
        [0.2, 0.4],
        [0.4, 9.0],
    )
    hdus = [fits.PrimaryHDU(), energy]
    if product == "RMF":
        hdus.append(axis("EBOUNDS", "E_MIN", "E_MAX", [0.1, 3.0], [3.0, 12.0]))
    out = io.BytesIO()
    fits.HDUList(hdus).writeto(out)
    query = ProcessedProduct(**SELECT, product_type=product)
    summary = response_summary(out.getvalue(), query)
    assert summary["scope"] == "instrument_response_only"
    axes = summary["axes"]
    assert axes["incident_energy"]["min"] == 0.2
    assert axes["incident_energy"]["max"] == 9.0
    assert axes["incident_energy"]["bins"] == 2
    if product == "RMF":
        assert axes["channel_energy_bounds"]["min"] == 0.1
        assert axes["channel_energy_bounds"]["max"] == 12.0
    else:
        assert "channel_energy_bounds" not in axes
    with pytest.raises(ValueError, match="DETNAM"):
        response_summary(out.getvalue(), query.model_copy(update={"detnam": "FXTA"}))
