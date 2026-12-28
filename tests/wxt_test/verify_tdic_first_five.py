"""Opt-in TDIC cross-check for the real private export, independent of MCP acceptance.

Supply EP_TDIC_TOKEN in the environment. Print only aggregate evidence, never
account information, records, credentials, review text or product locations.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from importlib.resources import files

from pydantic import SecretStr
from run_http_first_five import HERE, check_observation, first_five

from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.ep_observations import LiveFXTObservationProvider
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import LiveEPProvider
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.ep_api import CandidateQuery
from ep_mcp.models.tdic import LatestTA, MeasuredFXT, RecentWXT
from ep_mcp.services.measurement_validation import validate_observation_metadata
from ep_mcp.services.metadata import MetadataResolver


async def verify(token: SecretStr) -> None:
    rows = first_five(HERE / "candidates.json")
    times = [datetime.fromisoformat(row["obs_time"]) for row in rows]
    times = [t if t.tzinfo else t.replace(tzinfo=UTC) for t in times]
    query = CandidateQuery(
        start=min(times) - timedelta(seconds=2), end=max(times) + timedelta(seconds=2)
    )
    resolver = MetadataResolver(
        files("ep_mcp.services").joinpath("data/scientific_defaults.yaml")
    )
    ids = [int(row["id"]) for row in rows]
    async with LiveEPProvider(resolver, query, token) as ep:
        latest = {o.identity.id for o in ep.list_candidates()}
        print("Latest revision matches", sum(str(i) in latest for i in ids))
        for row, key in zip(rows, ids, strict=True):
            await ep.resolve_missing(str(key))
            obs = ep.get_candidate(str(key))
            if obs is None or not validate_observation_metadata(obs).valid:
                raise ValueError("Unresolved detection or inconsistent provenance")
            check_observation(row, obs.model_dump(mode="json"))
            page = await read_processed(ep, RecentWXT(after_so_id=key - 1, limit=1))
            records = page.native["data"]
            if (
                not isinstance(records, list)
                or not records
                or not isinstance(records[0], dict)
            ):
                raise ValueError("Missing incremental record")
            record = records[0]
            if record.get("so_id") != key or record.get("obs_id") != row["obs_id"]:
                raise ValueError("Incremental identity mismatch")
            if obs.provenance.context.serializer == "TDICSourceObservation":
                for field in (
                    "ra",
                    "dec",
                    "flux",
                    "flux_err",
                    "pos_err",
                    "obs_start",
                    "source_id",
                ):
                    if (
                        field not in record
                        or record[field] != obs.provenance.payload[field]
                    ):
                        raise ValueError("Inconsistent measurement: " + field)
                reported = obs.localization.reported_radius_arcsec
                if row.get("pos_err") is not None and (
                    reported is None or round(reported.value, 3) != float(row["pos_err"])
                ):
                    raise ValueError("Detail arcminutes disagree with the export display in arcseconds")
        print("Resolved and checked", len(rows))
        ta = await read_processed(ep, LatestTA(so_ids=ids))
        print("Latest decision rows", len(ta.native["data"]))
    async with LiveFXTObservationProvider(
        EPCredential(token), policy=HttpPolicy()
    ) as fxt:
        for row in rows:
            queries = [
                MeasuredFXT(ra=row["ra"], dec=row["dec"], radius_arcsec=210, limit=5)
            ]
            if row.get("source_id") is not None:
                queries.append(MeasuredFXT(source_id=int(row["source_id"]), limit=5))
            for request in queries:
                result = await read_processed(fxt, request)
                print(
                    "FXT",
                    "source" if request.source_id else "cone",
                    result.native["count"],
                    "more",
                    result.native["has_more"],
                )


if __name__ == "__main__":
    try:
        asyncio.run(verify(SecretStr(os.environ["EP_TDIC_TOKEN"])))
    except Exception as exc:
        raise SystemExit("TDIC verification failed: " + type(exc).__name__) from None
