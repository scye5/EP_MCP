"""Offline MCP round trips through all three HTTP response parsers."""

import asyncio
import hashlib
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session

from ep_mcp.adapters.ep import FixtureEPProvider
from ep_mcp.adapters.gaia import GaiaProvider
from ep_mcp.adapters.ned import NedProvider
from ep_mcp.adapters.simbad import AsyncSimbadProvider
from ep_mcp.models.observation import SourceObservation
from ep_mcp.services.association import AssociationResult
from ep_mcp.services.metadata import MetadataResolver
from ep_mcp.services.normalize import normalize
from ep_mcp.tools.association import register_association

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def responses(isolated: bool) -> list[bytes]:
    simbad = json.loads((FIXTURES / "simbad_synthetic_cone.json").read_bytes())
    for name, unit in (
        ("coo_err_maj", "mas"),
        ("coo_err_min", "mas"),
        ("coo_err_angle", "deg"),
    ):
        simbad["metadata"].append({"name": name, "unit": unit})
    row = simbad["data"][0]
    row[1:3] = [
        "Synthetic isolated" if isolated else "Gaia DR3 9007199254740993",
        10.025 if isolated else 10,
    ]
    simbad["data"] = [row + [None, None, None]]

    gaia = ET.parse(FIXTURES / "gaia/synthetic.xml")
    table = gaia.find(".//TABLEDATA")
    assert table is not None
    for extra in list(table)[0 if isolated else 1 :]:
        table.remove(extra)
    ned = "empty.xml" if isolated else "synthetic_association.xml"
    return [
        json.dumps(simbad).encode(),
        (FIXTURES / "ned" / ned).read_bytes(),
        ET.tostring(gaia.getroot()),
    ]


@pytest.mark.parametrize(
    "isolated", [False, True], ids=["cross-identification", "weak-isolated"]
)
def test_offline_mcp_association(isolated):
    payloads = responses(isolated)
    gaia_table = ET.fromstring(payloads[2])
    table = gaia_table.find(".//TABLE")
    for field in table.findall("FIELD")[1:]:
        table.remove(field)
    for row in table.findall(".//TR"):
        del row[1:]
    gaia_ids = ET.tostring(gaia_table)
    policy = MetadataResolver(FIXTURES.parents[1] / "config/scientific_defaults.yaml")
    context = next(FixtureEPProvider(policy).list_candidates()).provenance.context
    observation = normalize(
        SourceObservation(
            id="synthetic:mcp",
            ra=10,
            dec=0,
            pos_err=0.5,
            obs_time="2026-01-01T12:00:00Z",
        ),
        context,
        policy,
    )

    reference = observation.metadata["coordinate_reference"]
    observation.metadata["coordinate_reference"] = reference.model_copy(
        update={"value": "ICRS", "status": "confirmed", "evidence": "Synthetic ICRS geometry"}
    )

    def transport(body):
        return httpx.MockTransport(lambda req: httpx.Response(200, content=body))

    def gaia_response(req):
        body = gaia_ids if "CONTAINS" in req.url.params["QUERY"] else payloads[2]
        return httpx.Response(200, content=body)

    async def run():
        async with (
            AsyncSimbadProvider(transport=transport(payloads[0])) as simbad,
            NedProvider(transport=transport(payloads[1])) as ned,
            GaiaProvider(transport=httpx.MockTransport(gaia_response)) as gaia,
        ):
            server = FastMCP("synthetic-offline-association")
            register_association(server, simbad=simbad, ned=ned, gaia=gaia)
            async with create_connected_server_and_client_session(server) as client:
                (tool,) = (await client.list_tools()).tools
                assert (
                    tool.name == "search_catalog_counterparts"
                    and tool.annotations.readOnlyHint
                )
                reply = await client.call_tool(
                    tool.name,
                    {
                        "observation": observation.model_dump(mode="json"),
                        "search": {
                            "frame": "ICRS",
                            "padding_arcsec": 70,
                            "rationale": "synthetic extended search",
                        },
                    },
                )
                assert not reply.isError, reply.content
                return AssociationResult.model_validate(reply.structuredContent)

    result = asyncio.run(run())
    assert any("host centroid" in note for note in result.assumptions)
    assert any("selection-matched" in note for note in result.assumptions)
    assert [q.outcome.provider for q in result.queries] == ["SIMBAD", "NED", "Gaia"]
    assert [q.evidence[-1].response_sha256 for q in result.queries] == [
        hashlib.sha256(body).hexdigest()
        for body in (*payloads[:2], gaia_ids if isolated else payloads[2])
    ]
    assert [q.outcome.status for q in result.queries] == (
        ["ok", "empty", "empty"] if isolated else ["ok"] * 3
    )
    if isolated:
        assert result.status == "single_candidate"
        (group,) = result.alternatives
        (candidate,) = group.measurements
        assert candidate.separation_arcsec == pytest.approx(90)
        # The search uses the adopted radius and padding. Scoring uses the
        # reported 0.5 arcmin radius at 90% containment.
        localization = result.observation.localization
        assert localization.radius_arcsec is not None
        assert localization.radius_arcsec.value == 210
        assert localization.reported_radius_arcsec is not None
        assert localization.reported_radius_arcsec.value == 30
        assert result.observation.metadata["pos_err_containment_probability"].value == 0.9
        assert candidate.score_basis == "ep_only"
        assert candidate.mahalanobis_squared == pytest.approx(2 * (90 / 30) ** 2 * math.log(10))
        assert candidate.likelihood_ratio is None
    else:
        assert result.status == "ambiguous"
        groups = sorted(result.alternatives, key=lambda g: len(g.measurements))
        assert [
            [m.source.provenance[0].provider for m in g.measurements] for g in groups
        ] == [["NED"], ["Gaia", "SIMBAD"]]
        assert groups[0].measurements[0].separation_arcsec < 0.1
        assert (
            groups[1].measurements[0].propagated_to_tcb_jyear == result.epoch_tcb_jyear
        )
