"""Contract replay of the mission archives' observed field names, units and encodings."""

import asyncio
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx
import pytest

from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.mission_tables import (
    ErositaCatalogueProvider,
    RosatCoverageProvider,
    RosatPleiadesProvider,
)
from ep_mcp.adapters.xray_surveys import (
    RosatPointedProvider,
    RosatProvider,
    ErositaLimitProvider,
)
from ep_mcp.models.archive import Cone, EquatorialPosition

FIX = Path(__file__).parents[1] / "fixtures/mission_tables"
CENTER = EquatorialPosition(ra_deg=201.365, dec_deg=-43.019, frame="ICRS")
REGION = Cone(center=CENTER, radius=1.5, unit="arcmin")


def replay(provider, body, *, operation="query_history", arg=CENTER, **kwargs):
    requests = []

    def serve(request):
        requests.append(request)
        if isinstance(body, Exception):
            raise body
        return httpx.Response(200, content=body)

    async def run():
        async with provider(
            transport=httpx.MockTransport(serve), policy=HttpPolicy(retries=0), **kwargs
        ) as client:
            return await getattr(client, operation)(arg)

    return asyncio.run(run()), requests


@pytest.mark.parametrize("cat", ["DR1_Main", "DR1_Hard", "DR2_Main", "DR2_Hard"])
def test_native_cone(cat):
    result, req = replay(
        ErositaCatalogueProvider,
        (FIX / (cat + ".xml")).read_bytes(),
        operation="cone_search",
        arg=REGION,
        catalogue=cat,
    )
    params = req[0].url.params
    assert params["CAT"] == cat and float(params["SR"]) == pytest.approx(0.025)
    (item,) = result.items
    assert result.outcome.release == cat
    assert item.instrument == "eROSITA" and item.observation_id is None
    assert item.provenance[0].record_id == item.original["row"]["detuid"]
    hard = cat.endswith("Hard")
    assert (item.band.low_kev, item.band.high_kev) == ((2.3, 5) if hard else (0.2, 2.3))
    i = 3 if hard else 1
    assert item.measurement.value == float(item.original["row"][f"ml_flux_{i}"])
    assert item.measurement.unit == item.original["units"][f"ml_flux_{i}"]
    assert item.detection_likelihood == float(
        item.original["row"]["det_like_3" if hard else "det_like_0"]
    )
    assert 0 <= item.original["separation_arcsec"] <= 90
    if cat == "DR2_Hard":
        assert (
            result.outcome.status == "partial" and item.measurement.error_minus is None
        )
        assert item.original["units"]["ml_flux_lowerr_3"] == "count.s**-1"
    else:
        assert result.outcome.status == "ok" and item.measurement.error_minus > 0
    assert item.measurement.error_plus > 0


@pytest.mark.parametrize(
    "name,provider,likelihood",
    [("allsky", RosatProvider, "ExiML"), ("pointed", RosatPointedProvider, "LhMdet")],
)
def test_rosat_tables(name, provider, likelihood):
    result, req = replay(provider, (FIX / (name + ".xml")).read_bytes())
    item = result.items[0]
    assert float(req[0].url.params["-c.rs"]) == 90
    assert likelihood in req[0].url.params["-out"].split(",")
    assert item.detection_likelihood == float(item.original["row"][likelihood])
    assert item.measurement.unit == "ct/s" and item.measurement.error_plus > 0
    assert item.instrument == "PSPC" and item.kind == "detection"
    assert item.observation_id == item.original["row"].get("ObsID")


def test_published_rosat_limits():
    result, _ = replay(RosatPleiadesProvider, (FIX / "pleiades.xml").read_bytes())
    assert result.outcome.status == "nondetection"
    item = result.items[0]
    assert item.provenance[0].record_id == "HCG 245" and item.kind == "upper_limit"
    assert (
        item.measurement.value == pytest.approx(0.00878)
        and item.measurement.unit == "ct/s"
    )
    assert item.band is None


def test_pointing_discovery():
    result, req = replay(
        RosatCoverageProvider,
        (FIX / "rosmaster.xml").read_bytes(),
        operation="query_coverage",
        arg=REGION,
    )
    assert result.outcome.status == "ok" and result.outcome.coverage == "unknown"
    assert float(req[0].url.params["SIZE"]) == pytest.approx(0.05)
    item = result.items[0]
    assert item.observation_id == "RH701971N00" and item.instrument == "HRI"
    assert item.exposure.value == 1720 and item.footprint is None


@pytest.mark.parametrize(
    "provider,file,method,arg",
    [
        (ErositaCatalogueProvider, "DR1_Main", "query_history", CENTER),
        (RosatPleiadesProvider, "pleiades", "query_history", CENTER),
        (RosatCoverageProvider, "rosmaster", "query_coverage", REGION),
        (RosatPointedProvider, "pointed", "query_history", CENTER),
    ],
)
def test_empty_vs_failed(provider, file, method, arg):
    root = ET.parse(FIX / (file + ".xml")).getroot()
    for parent in root.iter():
        for el in list(parent):
            if (el.tag.endswith("INFO") and el.get("value") == "OVERFLOW") or el.get(
                "name"
            ) == "matches":
                parent.remove(el)
    data = root.find(".//{*}DATA")
    data.clear()
    ET.SubElement(data, "TABLEDATA")
    result, _ = replay(provider, ET.tostring(root), operation=method, arg=arg)
    assert result.outcome.status == "empty" and result.outcome.coverage == "unknown"
    for payload, status in [
        (
            b"<VOTABLE><INFO name='QUERY_STATUS' value='ERROR'/></VOTABLE>",
            "unavailable",
        ),
        (b"<broken", "partial"),
        (httpx.ConnectError("offline"), "unavailable"),
    ]:
        failed, _ = replay(provider, payload, operation=method, arg=arg)
        assert failed.outcome.status == status and not failed.items


def test_invalid_queries():
    with pytest.raises(ValueError):
        ErositaCatalogueProvider("DR3_Main")
    with pytest.raises(ValueError):
        ErositaLimitProvider(release="DR2_eRASSc3", band="021")
    with pytest.raises(ValueError):
        RosatPointedProvider(radius_arcsec=3601)
    result, req = replay(
        ErositaCatalogueProvider,
        b"",
        operation="cone_search",
        arg=Cone(center=CENTER, radius=65, unit="arcmin"),
    )
    assert result.outcome.status == "invalid_input" and not req
