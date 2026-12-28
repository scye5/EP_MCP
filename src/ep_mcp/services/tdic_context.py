"""Bounded TDIC context for live candidate vetting. Never infer a fit from a pointing."""

import asyncio
import re
from datetime import UTC, datetime

from pydantic import JsonValue, ValidationError

from ep_mcp.adapters.ep_observations import LiveFXTObservationProvider
from ep_mcp.adapters.live_ep import LiveEPError, LiveEPProvider
from ep_mcp.adapters.tdic_processed import read_processed
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.ep_observations import FXTSearchQuery
from ep_mcp.models.observation import Observation
from ep_mcp.services.coordinates import separation_arcsec
from ep_mcp.services.published_ep import notice_alias
from ep_mcp.services.tdic_spectral_audit import audit_spectral_products
from ep_mcp.models.tdic import (
    FirstObservation,
    FluxAudit,
    FXTProductTarget,
    LatestTA,
    MeasuredFXT,
    ProcessedProduct,
    ProcessedQuery,
    ProductMetadataQuery,
    ResolveTarget,
    TAHistory,
    TDICEvidence,
    WXTHistory,
)


def audit_flux(
    branch: str,
    index: int,
    evidence_id: str,
    row: dict[str, JsonValue],
    center: EquatorialPosition | None = None,
) -> FluxAudit:
    """Read explicit metadata on the measurement itself, preserving nulls and zero."""
    distance = None
    if center and row.get("ra") is not None and row.get("dec") is not None:
        point = EquatorialPosition.model_validate(
            dict(ra_deg=row["ra"], dec_deg=row["dec"], frame="FK5_J2000")
        )
        distance = separation_arcsec(center, point)
    return FluxAudit.model_validate(
        {
            "branch": branch,
            "index": index,
            "separation_arcsec": distance,
            "within_search_radius": distance <= 210 if distance is not None else None,
            "evidence_id": evidence_id,
            **{
                k: row.get(k)
                for k in (
                    "obs_id",
                    "so_id",
                    "fxt_so_id",
                    "source_id",
                    "flux",
                    "flux_err",
                )
            },
            "flux_band": row.get("flux_band"),
            "error_definition": row.get("flux_err_definition"),
            "error_confidence": row.get("flux_err_confidence"),
            "absorption": row.get("flux_absorption"),
        },
        strict=True,
    )


def product_target(
    table: dict[str, JsonValue], rows: list[tuple[dict[str, JsonValue], str]]
) -> FXTProductTarget:
    """Report FITS target coordinates and offsets without assigning an extraction ID."""
    extension, primary = table.get("header"), table.get("primary_target")
    h = dict(primary) if isinstance(primary, dict) else {}
    if isinstance(extension, dict):
        h.update(extension)
    name = h.get("OBJECT")
    frame = h.get("RADESYS") or h.get("RADECSYS")
    equinox = h.get("EQUINOX")
    result = FXTProductTarget(
        object_name=name if isinstance(name, str) else None,
        fits_frame=frame if isinstance(frame, str) else None,
        fits_equinox=float(equinox) if isinstance(equinox, (float, int)) else None,
    )
    ra, dec = h.get("RA_OBJ"), h.get("DEC_OBJ")
    if not isinstance(ra, (int, float)) or not isinstance(dec, (int, float)):
        return result
    if not 0 <= ra <= 360 or not -90 <= dec <= 90:
        return result
    result.position = [ra, dec]
    if result.fits_frame != "FK5" or result.fits_equinox != 2000:
        return result
    target = EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="FK5_J2000")
    for row, evidence_id in rows:
        if (
            type(row.get("fxt_so_id")) is int
            and row.get("ra") is not None
            and row.get("dec") is not None
        ):
            pos = EquatorialPosition.model_validate(
                dict(ra_deg=row["ra"], dec_deg=row["dec"], frame="FK5_J2000")
            )
            key = str(row["fxt_so_id"])
            result.catalogue_offsets_arcsec[key] = separation_arcsec(target, pos)
            evidence = result.catalogue_evidence_ids.setdefault(key, [])
            if evidence_id not in evidence:
                evidence.append(evidence_id)
    return result


async def collect_context(
    obs: Observation, wxt: LiveEPProvider, fxt: LiveFXTObservationProvider | None
) -> TDICEvidence:
    """Collect independent branches. Keep missing coverage and unsuccessful reads explicit."""
    out = TDICEvidence()
    summary = out.summary
    loc = obs.localization
    start = obs.timing.obs_time
    key = obs.identity.so_id or obs.identity.id
    if not key or not key.isdecimal() or not 0 < int(key) <= 2147483647:
        summary.gaps["identity"] = "missing_so_id"
        return out
    center = (
        EquatorialPosition(ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000")
        if loc.ra is not None and loc.dec is not None
        else None
    )
    so = int(key)
    source = obs.identity.source_id
    sid = (
        int(source)
        if source and source.isdecimal() and 0 < int(source) <= 2147483647
        else None
    )

    async def read(
        label: str, query: ProcessedQuery, *, fxt_metadata: bool = False
    ) -> list[dict[str, JsonValue]]:
        provider = (
            fxt
            if fxt_metadata
            or isinstance(query, MeasuredFXT)
            or (isinstance(query, ProcessedProduct) and query.instrument == "FXT")
            else wxt
        )
        if provider is None:
            summary.gaps[label] = "unavailable"
            return []
        try:
            result = await read_processed(provider, query)
            data = result.native["data"]
            rows = (
                [r for r in data if isinstance(r, dict)]
                if isinstance(data, list)
                else []
            )
            if isinstance(query, (WXTHistory, MeasuredFXT)):
                audits = [
                    audit_flux(label, i, result.provenance.evidence_id, r, center)
                    for i, r in enumerate(rows)
                ]
                out.flux_rows.extend(audits)
            out.reads[label] = result
            summary.rows[label] = (
                len(rows) if isinstance(data, list) else int(data is not None)
            )
            if result.native.get("has_more") or result.native.get("next_cursor"):
                summary.gaps[label] = "truncated"
            return rows
        except LiveEPError as exc:
            summary.gaps[label] = exc.kind
        except ValidationError:
            summary.gaps[label] = "invalid_response"
        return []

    async def resolve_name() -> None:
        name = next(
            (
                name
                for name in (obs.identity.ep_name, obs.identity.wxt_name)
                if name and re.fullmatch(r"EP\d{6}[a-z]", name.strip(), re.I)
            ),
            None,
        )
        if name is None:
            alias = notice_alias(obs)
            if alias is None:
                return
            name = alias[0]
        rows = await read("target_resolution", ResolveTarget(name=name.strip()))
        if rows and sid is not None and rows[0].get("source_id") is not None:
            summary.target_source_id_match = rows[0]["source_id"] == sid
            if not summary.target_source_id_match:
                summary.gaps["target_resolution"] = "conflicting_source_id"

    async def products(instrument: str, obs_id: str, detnam: str, version: str) -> None:
        kinds = ("LC", "PHA", "ARF", "RMF") if instrument == "FXT" else ("LC", "PHA")
        for typ in kinds:
            label = f"{instrument}_{typ}"
            try:
                q = ProcessedProduct(
                    instrument=instrument,
                    obs_id=obs_id,
                    detnam=detnam,
                    version=version,
                    product_type=typ,
                    limit=8,
                )
            except ValidationError:
                summary.gaps[label] = "invalid_selector"
                continue
            items = await read(label, q)
            if len(items) > 1:
                summary.gaps[label] = "ambiguous_product"
            elif len(items) == 1 and not summary.gaps.get(label):
                metadata = await read(
                    label + "_metadata",
                    ProductMetadataQuery.model_validate(
                        {"product_id": items[0]["product_id"]}, strict=True
                    ),
                    fxt_metadata=instrument == "FXT",
                )
                if not metadata:
                    continue
                if metadata != items:
                    summary.gaps[label + "_metadata"] = "manifest_metadata_conflict"
                    continue
                await read(
                    label + "_sample",
                    q.model_copy(update={"product_id": items[0]["product_id"]}),
                )
                sample = out.reads.get(label + "_sample")
                if sample and sample.native.get("response"):
                    summary.response_summaries.append(label)
                if sample and sample.native.get("table"):
                    summary.numerical_tables.append(label)
                    table = sample.native["table"]
                    if instrument != "FXT" or not isinstance(table, dict):
                        continue
                    if sample.native.get("data") != metadata or not sample.content_provenance:
                        summary.gaps[label + "_sample"] = "unverified_product_identity"
                        continue
                    measurements = [
                        (row, response.provenance.evidence_id)
                        for response in out.reads.values()
                        if isinstance(response.query, MeasuredFXT)
                        for row in (
                            response.native["data"]
                            if isinstance(response.native["data"], list)
                            else []
                        )
                        if isinstance(row, dict)
                        and (row.get("obs_id"), row.get("detnam")) == (obs_id, detnam)
                    ]
                    target = product_target(table, measurements)
                    target.product_id = str(items[0]["product_id"])
                    target.obs_id = obs_id
                    target.detector = detnam
                    target.version = version
                    target.content_evidence_id = sample.content_provenance.evidence_id
                    out.fxt_product_targets[label] = target

    async def wxt_branch() -> None:
        try:
            body, ev = await wxt.source_observation_detail(so)
            detail = body["data"]
            if (
                not isinstance(detail, dict)
                or detail.get("obs_id") != obs.identity.obs_id
                or (sid and detail.get("source_id") != sid)
            ):
                summary.gaps["identity"] = "conflicting_so"
                return
            out.flux_rows.append(
                audit_flux("wxt_detail", 0, ev.evidence_id, detail, center)
            )
            out.detail_provenance = ev
            out.wxt_detail = detail
            summary.rows["wxt_detail"] = 1
        except (LiveEPError, ValidationError) as exc:
            summary.gaps["wxt_detail"] = getattr(exc, "kind", "invalid_response")
        await read("ta_history", TAHistory(so_id=so))
        await read("ta_latest", LatestTA(so_ids=[so]))
        if sid:
            await read("first_observation", FirstObservation(source_id=sid))
        if start and loc.ra is not None and loc.dec is not None:
            rows = await read(
                "wxt_prior",
                WXTHistory(
                    ra=loc.ra, dec=loc.dec, radius_arcsec=210, obs_time_before=start
                ),
            )
            summary.distinct_prior_observations = len(
                {r.get("obs_id") for r in rows if r.get("obs_id")}
            )
        else:
            summary.gaps["wxt_prior"] = "missing_time_or_position"
        det = obs.pipeline.detnam
        if obs.identity.obs_id and det and obs.pipeline.version:
            await products("WXT", obs.identity.obs_id, det, obs.pipeline.version)
        else:
            summary.gaps["WXT_products"] = "missing_selector"

    async def pages(label: str, query: MeasuredFXT) -> None:
        for page in range(3):
            name = label if page == 0 else f"{label}_{page + 1}"
            await read(name, query)
            if summary.gaps.get(name) != "truncated" or page == 2:
                break
            cursor = out.reads[name].native["next_after_fxt_so_id"]
            query = query.model_copy(update={"after_fxt_so_id": cursor})
            del summary.gaps[name]

    async def fxt_branch() -> None:
        if fxt is None:
            summary.gaps["fxt"] = "unavailable"
            return
        if sid:
            await pages("fxt_source", MeasuredFXT(source_id=sid, limit=500))
        if loc.ra is None or loc.dec is None or start is None:
            summary.gaps["fxt_cone"] = "missing_position_or_time"
            return
        await pages(
            "fxt_cone",
            MeasuredFXT(ra=loc.ra, dec=loc.dec, radius_arcsec=210, limit=500),
        )
        matches = set()
        for audit in out.flux_rows:
            if audit.branch.startswith("fxt_cone") and audit.within_search_radius:
                data = out.reads[audit.branch].native["data"]
                if isinstance(data, list):
                    row = data[audit.index]
                    if isinstance(row, dict) and isinstance(row.get("detnam"), str):
                        matches.add((audit.obs_id, row["detnam"]))
        if not matches:
            return
        try:
            result = await fxt.search(
                FXTSearchQuery(
                    position=EquatorialPosition(
                        ra_deg=loc.ra, dec_deg=loc.dec, frame="FK5_J2000"
                    ),
                    radius_arcsec=210,
                    limit=100,
                )
            )
            out.pointing_provenance = result.provenance
            selection = result.observations
            if selection is None:
                summary.gaps["fxt_pointing"] = "unavailable"
                return
            if selection.truncated:
                summary.gaps["fxt_pointing"] = "truncated"
            possible = []
            for p in selection.pointings:
                if (
                    (p.obs_id, p.detnam) not in matches
                    or not p.obs_start
                    or not p.version
                ):
                    continue
                epoch = datetime.fromisoformat(p.obs_start)
                if epoch.tzinfo is None:
                    epoch = epoch.replace(tzinfo=UTC)
                if epoch >= start:
                    possible.append((epoch, p))
            if not possible:
                summary.gaps["FXT_products"] = "no_matching_followup_selector"
                return
            _, point = min(
                possible,
                key=lambda pair: (pair[0], pair[1].obs_id, pair[1].detnam or ""),
            )
            out.pointing = point.model_dump(mode="json")
            if point.detnam and point.version:
                await products("FXT", point.obs_id, point.detnam, point.version)
                out.fxt_spectral_audit = audit_spectral_products(out.reads)
                for kind, link in (
                    ("ARF", out.fxt_spectral_audit.arf),
                    ("RMF", out.fxt_spectral_audit.rmf),
                ):
                    if link.mode.status in {"mismatch", "ambiguous"}:
                        summary.gaps[f"FXT_{kind}_mode"] = link.mode.status
        except (LiveEPError, ValueError) as exc:
            summary.gaps["fxt_pointing"] = getattr(exc, "kind", "invalid_response")

    await asyncio.gather(wxt_branch(), fxt_branch(), resolve_name())
    out.flux_rows.sort(key=lambda r: (r.branch, r.index))
    summary.numerical_tables.sort()
    summary.response_summaries.sort()
    summary.outside_search_radius = sum(
        r.within_search_radius is False for r in out.flux_rows
    )
    summary.audited_rows = len(out.flux_rows)
    summary.missing_bands = sum(r.flux_band is None for r in out.flux_rows)
    summary.missing_error_definitions = sum(
        r.flux_err is not None
        and (r.error_definition is None or r.error_confidence is None)
        for r in out.flux_rows
    )
    return out
