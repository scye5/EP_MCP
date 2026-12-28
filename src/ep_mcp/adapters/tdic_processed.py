"""Bounded processed metadata operations from the live TDIC OpenAPI."""

from datetime import UTC
from urllib.parse import urlencode

from ep_mcp.adapters.live_ep import AuthenticatedTDIC, LiveEPError, _validate
from ep_mcp.adapters.tdic_archive import read_archive, read_product_metadata
from ep_mcp.models.tdic import (
    FirstObservation,
    ProductMetadataQuery,
    ResolveTarget,
    ResolvedTarget,
    NoMatchHistory,
    WXTObservations,
    ProcessedProduct,
    ProcessedQuery,
    TAHistory,
    WXTHistory,
    Decisions,
    FXTPage,
    LatestTA,
    MeasuredFXT,
    RecentWXT,
    TDICRead,
    WXTPage,
)


async def _resolve_target(provider: AuthenticatedTDIC, query: ResolveTarget) -> TDICRead:
    params = {"obj": query.name}
    body, evidence = await provider._read("/ep/data/nss/solve", params)
    if not isinstance(body, dict) or not isinstance(body.get("obj"), str) or not body["obj"].strip():
        raise LiveEPError("invalid_response", "Malformed TDIC target resolution.")
    sid, resolver = body.get("id"), body.get("resolver_type")
    if sid is not None and resolver == "proposal_target":
        raise LiveEPError("invalid_response", "TDIC target identity is inconsistent.")
    target = _validate(ResolvedTarget, {
        "name": body["obj"], "source_id": sid, "resolver_type": resolver,
        "ra_deg": body.get("ra"), "dec_deg": body.get("dec"),
        "kind": "tdic_source" if sid is not None else
                "proposal_target" if resolver == "proposal_target" else "coordinates",
    }, "Invalid TDIC resolved target.")
    evidence.source_url += "?" + urlencode(params)
    if target.source_id is not None:
        evidence.record_id = str(target.source_id)
    return TDICRead(query=query, native={"data": [target.model_dump(mode="json")]},
                    provenance=evidence, synthetic=provider.synthetic)


async def read_processed(
    provider: AuthenticatedTDIC, query: ProcessedQuery
) -> TDICRead:
    """Read one page through the matching connection-owned authorization scope."""
    await provider.revalidate()
    if isinstance(query, ProductMetadataQuery):
        return await read_product_metadata(provider, query)
    if isinstance(query, ResolveTarget):
        return await _resolve_target(provider, query)
    fxt = isinstance(query, MeasuredFXT) or (
        isinstance(query, ProcessedProduct) and query.instrument == "FXT"
    )
    roles = {"FXT_ACCESS", "FXT_VIEW"} if fxt else {"WXT_ACCESS", "TA_TOOLS"}
    if isinstance(query, WXTObservations):
        roles = {"WXT_ACCESS"}
    if isinstance(query, (TAHistory, WXTHistory, NoMatchHistory)):
        roles = {"TA_TOOLS"}
    if not roles.intersection(provider.granted):
        raise LiveEPError("forbidden", "Missing TDIC instrument permission.")
    if isinstance(query, (NoMatchHistory, WXTObservations)):
        return await _observations(provider, query)
    if isinstance(query, ProcessedProduct):
        return await read_archive(provider, query)
    if isinstance(query, (TAHistory, FirstObservation, WXTHistory)):
        return await _history(provider, query)
    params = {}
    if isinstance(query, LatestTA):
        route = "ta_decisions"
        params["so_ids"] = ",".join(map(str, query.so_ids))
    elif isinstance(query, RecentWXT):
        route = "wxt_source_observations/recent"
        params.update(after_so_id=str(query.after_so_id), limit=str(query.limit))
        if query.created_after:
            params["created_after"] = query.created_after.astimezone(UTC).isoformat()
    else:
        route = "fxt_source_observations"
        params.update(
            after_fxt_so_id=str(query.after_fxt_so_id), limit=str(query.limit)
        )
        if query.source_id is not None:
            params["source_id"] = str(query.source_id)
        else:
            params.update(
                ra=str(query.ra), dec=str(query.dec), radius=str(query.radius_arcsec)
            )
    body, evidence = await provider._read("/ep/api/datacenter/" + route, params)
    error = "Inconsistent TDIC processed metadata page."
    if isinstance(query, LatestTA):
        decisions = _validate(Decisions, body, error)
        if len(decisions.data) > len(query.so_ids):
            raise LiveEPError("invalid_response", error)
    else:
        if isinstance(query, RecentWXT):
            page = _validate(WXTPage, body, error)
            ids = [row.so_id for row in page.data]
            before, after = query.after_so_id, page.next_after_so_id
        else:
            fx = _validate(FXTPage, body, error)
            if query.source_id and any(
                row.source_id != query.source_id for row in fx.data
            ):
                raise LiveEPError("invalid_response", error)
            ids = [row.fxt_so_id for row in fx.data]
            before, after = query.after_fxt_so_id, fx.next_after_fxt_so_id
            page = fx
        if (
            page.count != len(ids)
            or len(ids) > query.limit
            or ids != sorted(set(ids))
            or any(i <= before for i in ids)
            or (ids and after != ids[-1])
            or (page.has_more and not ids)
        ):
            raise LiveEPError("invalid_response", error)
    assert isinstance(body, dict)
    evidence.source_url += "?" + urlencode(params)
    return TDICRead(
        query=query,
        native=body,
        provenance=evidence,
        synthetic=provider.synthetic,
        pos_err_unit="arcmin" if isinstance(query, RecentWXT) else None,
    )


async def _history(
    provider: AuthenticatedTDIC,
    query: TAHistory | FirstObservation | WXTHistory,
) -> TDICRead:
    """Project legacy responses onto scientific fields, excluding TA contact details."""
    prefix = "/ep/api/datacenter/"
    error = LiveEPError("invalid_response", "Invalid historical TDIC response.")
    if isinstance(query, TAHistory):
        rows, evidence = await provider._read(prefix + f"so/{query.so_id}/ta_records")
        fields = {
            "id",
            "src_id",
            "category",
            "classification",
            "src_type",
            "simbad_name",
            "tags",
            "ref_flux",
            "update_date",
        }
    elif isinstance(query, FirstObservation):
        result, evidence = await provider._read(
            prefix + f"source/{query.source_id}/get_first_obs_date"
        )
        if not isinstance(result, dict) or "first_obs_date" not in result:
            raise error
        value = result["first_obs_date"]
        if value is not None and not isinstance(value, str):
            raise error
        return TDICRead(
            query=query,
            provenance=evidence,
            synthetic=provider.synthetic,
            native={"data": {"first_obs_date": value} if value else None},
        )
    else:
        params = dict(
            ra=str(query.ra),
            dec=str(query.dec),
            radius=str(query.radius_arcsec),
            view="compact",
        )
        if query.obs_time_before:
            params["obs_time_before"] = query.obs_time_before.astimezone(
                UTC
            ).isoformat()
        result, evidence = await provider._read(
            prefix + "wxt_source_observations", params
        )
        evidence.source_url += "?" + urlencode(params)
        if not isinstance(result, dict) or not isinstance(result.get("data"), list):
            raise error
        rows = result["data"]
        if len(rows) != result.get("count"):
            raise error
        fields = {
            "id",
            "so_id",
            "source_id",
            "obs_id",
            "obs_start",
            "obs_time",
            "flux",
            "flux_err",
            "flux_band",
            "flux_err_definition",
            "flux_err_confidence",
            "flux_absorption",
            "src_significance",
        }
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise error
    data = [
        {k: v for k, v in r.items() if k in fields} for r in rows if isinstance(r, dict)
    ]
    return TDICRead(
        query=query,
        provenance=evidence,
        synthetic=provider.synthetic,
        native={"data": data, "count": len(data)},
    )


async def _observations(
    provider: AuthenticatedTDIC, query: NoMatchHistory | WXTObservations
) -> TDICRead:
    """Read processing history or observation metadata without returning package URLs."""
    if isinstance(query, NoMatchHistory):
        path = "pipeline_no_match_history"
        params = {
            k: t.astimezone(UTC).isoformat()
            for k, t in (("start_time", query.start_time), ("end_time", query.end_time))
        }
        key = "observations"
        fields = {
            "so_id",
            "source_id",
            "current_type",
            "index_in_det",
            "ra",
            "dec",
            "status",
        }
    else:
        params = {"limit": str(query.limit), "levels": "2"}
        if query.source_id:
            path = f"source/{query.source_id}/wxt_observations"
        else:
            path = "wxt_observations_by_position"
            params.update(
                ra=str(query.ra),
                dec=str(query.dec),
                radius_arcsec=str(query.radius_arcsec),
            )
        key = "items"
        fields = {"record_id", "exposure_time", "pnt_ra", "pnt_dec"}
    fields.update({"obs_id", "detnam", "instrument", "obs_start", "version", "trigger"})
    body, ev = await provider._read("/ep/data_center/api/" + path, params)
    ev.source_url += "?" + urlencode(params)
    error = LiveEPError("invalid_response", "Inconsistent TDIC WXT observation result.")
    if (
        not isinstance(body, dict)
        or body.get("status") != "success"
        or not isinstance(body.get("data"), dict)
    ):
        raise error
    data = body["data"]
    rows = data.get(key)
    if (
        not isinstance(rows, list)
        or len(rows) != data.get("count")
        or not all(
            isinstance(r, dict)
            and r.get("obs_id")
            and (key == "items" or r.get("so_id"))
            for r in rows
        )
    ):
        raise error
    total = data.get("total", len(rows))
    if (
        type(total) is not int
        or total < len(rows)
        or (
            isinstance(query, WXTObservations)
            and (
                len(rows) > query.limit
                or (query.source_id and data.get("source_id") != query.source_id)
            )
        )
    ):
        raise error
    return TDICRead(
        query=query,
        provenance=ev,
        synthetic=provider.synthetic,
        native={
            "data": [
                {k: v for k, v in r.items() if k in fields}
                for r in rows
                if isinstance(r, dict)
            ],
            "count": len(rows),
            "total": total,
            "truncated": len(rows) < total,
        },
    )
