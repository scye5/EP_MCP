"""Read-only NADC evidence and independent IRSA AllWISE cone searches."""

import csv
import hashlib
import io
import json
import math
from datetime import UTC, datetime
from typing import Any

from pydantic import JsonValue

from ep_mcp.adapters import nadc
from ep_mcp.adapters.http import ArchiveHTTP, HttpPolicy
from ep_mcp.models.archive import EquatorialPosition
from ep_mcp.models.remote_archive import ArchiveEvidence, ArchiveLookup
from ep_mcp.services.coordinates import separation_arcsec, transform

TOOLS = {
    "rosat_2rxs": "query_historical_xray_evidence",
    "hiligt": "hilight_upperlimit",
    "alerts": "alert_search",
    "allwise": "query_allwise",
}
IRSA = "https://irsa.ipac.caltech.edu/TAP/"
VIZIER_ALLWISE = "https://vizier.cfa.harvard.edu"
VIZIER_ALLWISE_TABLE = "II/328/allwise"
VIZIER_ALLWISE_COLUMNS = (
    "AllWISE", "RAJ2000", "DEJ2000", "W1mag", "W2mag", "W3mag", "W4mag",
    "e_W1mag", "e_W2mag", "e_W3mag", "e_W4mag", "qph", "ccf", "ex",
)


def _center(q: ArchiveLookup) -> EquatorialPosition:
    return q.position if q.position.frame == "ICRS" else transform(q.position, "ICRS")


def arguments(q: ArchiveLookup) -> dict[str, JsonValue]:
    center = _center(q)
    ra, dec = center.ra_deg, center.dec_deg
    if q.dataset == "rosat_2rxs":
        return dict(
            ra_deg=ra,
            dec_deg=dec,
            radius_arcsec=q.radius_arcsec,
            providers=["heasarc"],
            heasarc_catalogs=["rass2rxs"],
        )
    if q.window:
        assert q.radius_arcsec is not None
        args: dict[str, JsonValue] = dict(
            ra=ra,
            dec=dec,
            radius=q.radius_arcsec / 3600,
            starttime=q.window.start.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            endtime=q.window.end.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        )
        if q.alert_from is not None:
            args["alert_from"] = q.alert_from
        return args
    if q.dataset == "allwise":
        return dict(ra=ra, dec=dec, radius=q.radius_arcsec)
    return dict(ra=ra, dec=dec)


def _inside(q: ArchiveLookup, ra: float, dec: float) -> bool:
    pos = EquatorialPosition(ra_deg=ra, dec_deg=dec, frame="ICRS")
    return separation_arcsec(pos, q.position) <= (q.radius_arcsec or 0)


def _wise(q: ArchiveLookup, rows: list[dict[str, Any]]) -> None:
    seen = set()
    for row in rows:
        key = row["source_id"].strip()
        if not key or key in seen or not _inside(q, row["ra"], row["dec"]):
            raise ValueError("Invalid AllWISE match")
        seen.add(key)
        for band in range(1, 5):
            mag = row[f"w{band}_mag"]
            if mag is not None and not math.isfinite(mag):
                raise ValueError("Invalid magnitude")
            error = row.get(f"w{band}_error")
            if error is not None and (not math.isfinite(error) or error < 0):
                raise ValueError("Invalid magnitude uncertainty.")
        if not row["ph_qual"] or not row["cc_flags"]:
            raise ValueError("Missing AllWISE flags")


def _parse(
    q: ArchiveLookup, obj: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    if q.dataset == "rosat_2rxs":
        data = obj["data"]
        state = data["catalog_status"]["rass2rxs"]
        rows = data["detections"]
        if (
            obj["status"] != "ok"
            or obj["errors"]
            or obj["warnings"]
            or any(obj["query"][key] != value for key, value in arguments(q).items())
            or state["status"] != "ok"
            or state["possibly_truncated"] is not False
            or state["detection_count"] != len(rows)
            or data["provider_status"]["heasarc"]["status"] != "ok"
        ):
            raise ValueError("Incomplete 2RXS query")
        for row in rows:
            if (
                row["catalog"] != "rass2rxs"
                or not row["source_name"]
                or row["is_upper_limit"] is not False
                or row["quantity_kind"] != "count_rate"
                or row["unit"] != "count/s"
                or row["energy_band"] != "0.1-2.4 keV"
                or not math.isfinite(row["value"])
                or not math.isfinite(row["error"])
                or row["error"] < 0
                or not _inside(q, row["ra_deg"], row["dec_deg"])
            ):
                raise ValueError("Unexpected 2RXS measurement")
        return rows, []
    if q.dataset == "allwise":
        if obj["code"] != 200 or obj.get("truncated") or obj.get("errors"):
            raise ValueError("AllWISE failed")
        _wise(q, obj["data"])
        return obj["data"], [
            "Catalogue completeness unknown. Preserve ph_qual and cc_flags."
        ]
    if q.dataset == "alerts":
        if obj["msg"] != "success" or not q.window:
            raise ValueError("Alert query failed")
        alerts = []
        seen = set()
        sources = {"atel": "ATel", "gcn_circular": "GCN Circular"}
        for row in obj["result"]:
            if q.alert_from is not None and row["alert_from"] != sources[q.alert_from]:
                raise ValueError("Unexpected alert source")
            stamp = datetime.fromisoformat(row["datetime"])
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
            if (
                q.window.start <= stamp <= q.window.end
                and _inside(q, row["ra"], row["dec"])
                and row["alert_from"] in ("GCN Circular", "ATel")
                and row["alert_id"]
            ):
                key = (row["alert_from"], str(row["alert_id"]))
                if key in seen:
                    continue
                seen.add(key)
                alerts.append(
                    {
                        k: row[k]
                        for k in (
                            "alert_from",
                            "alert_id",
                            "datetime",
                            "title",
                            "ra",
                            "dec",
                            "event_name",
                        )
                    }
                )
        return alerts, [
            "Centre matches only. Naive timestamps assumed UTC. Completeness unknown."
        ]
    # The cached summary mixes detections and limits and omits scientific metadata.
    if obj.get("error") or obj.get("errors"):
        raise ValueError("HiLIGT failed")
    records = []
    for mission in (
        "RosatSurvey",
        "RosatPointedHRI",
        "RosatPointedPSPC",
        "SwiftXRT",
        "XMMpnt",
        "XMMslew",
        "eROSITA",
    ):
        for row in obj.get(mission, []):
            if any(
                isinstance(v, str)
                and v.startswith("<")
                and math.isfinite(float(v[1:]))
                and float(v[1:]) > 0
                for k, v in row.items()
                if k.endswith("_flux")
            ):
                records.append({"mission": mission, "raw": row})
    return records, [
        "Cached 0.01 deg summary (24 h TTL). Rows containing '<' only. Units, band and confidence unverified. Do not use as formal limits."
    ]


async def remote(q: ArchiveLookup) -> ArchiveEvidence:
    tool = TOOLS[q.dataset]
    raw = await nadc._request(arguments(q), tool)
    rows, warnings = _parse(q, json.loads(raw))
    if (not rows and q.alert_from != "atel") or len(rows) > 500:
        raise ValueError("No confirmed result or too many rows")
    return ArchiveEvidence(
        lookup=q,
        route="nadc",
        operation=tool,
        endpoint=nadc.URL,
        records=rows,
        warnings=warnings,
        status="empty" if not rows else "partial" if warnings else "ok",
        retrieved_at=datetime.now(UTC),
        response_sha256=hashlib.sha256(raw.encode()).hexdigest(),
    )


async def irsa(q: ArchiveLookup) -> ArchiveEvidence:
    """IRSA TAP AllWISE Source Catalog. One extra row detects overflow."""
    center = _center(q)
    assert q.radius_arcsec is not None
    query = (
        "SELECT TOP 501 source_id,ra,dec,w1mpro,w2mpro,w3mpro,w4mpro,ph_qual,cc_flags,"
        "ext_flg,w1sigmpro,w2sigmpro,w3sigmpro,w4sigmpro "
        "FROM allwise_p3as_psd WHERE CONTAINS(POINT('ICRS',ra,dec),"
        f"CIRCLE('ICRS',{center.ra_deg},{center.dec_deg},{q.radius_arcsec / 3600}))=1"
    )
    async with ArchiveHTTP(IRSA, HttpPolicy(retries=0, read_seconds=25)) as client:
        raw = await client.get(
            "sync", dict(REQUEST="doQuery", LANG="ADQL", FORMAT="csv", QUERY=query)
        )
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not reader.fieldnames or reader.fieldnames[:3] != ["source_id", "ra", "dec"]:
        raise ValueError("Invalid IRSA table")
    rows = []
    for row in reader:
        rows.append(
            dict(
                source_id=row["source_id"],
                ra=float(row["ra"]),
                dec=float(row["dec"]),
                ph_qual=row["ph_qual"],
                ext_flg=row.get("ext_flg"),
                **{
                    f"w{i}_error": float(err)
                    if (err := row.get(f"w{i}sigmpro"))
                    else None
                    for i in range(1, 5)
                },
                cc_flags=row["cc_flags"],
                **{
                    f"w{i}_mag": float(v) if (v := row[f"w{i}mpro"]) else None
                    for i in range(1, 5)
                },
            )
        )
    _wise(q, rows)
    return ArchiveEvidence(
        lookup=q,
        route="irsa",
        operation="allwise_p3as_psd",
        endpoint=IRSA + "sync",
        records=rows[:500],
        warnings=["Truncated at 500 rows"] if len(rows) > 500 else [],
        status="partial" if len(rows) > 500 else "ok" if rows else "empty",
        retrieved_at=datetime.now(UTC),
        response_sha256=hashlib.sha256(raw).hexdigest(),
    )


def _vizier_wise_rows(q: ArchiveLookup, raw: bytes) -> list[dict[str, JsonValue]]:
    """Map the verified VizieR mirror schema while retaining native positions and flags."""
    lines = raw.decode("utf-8-sig").splitlines()
    if f"#Name: {VIZIER_ALLWISE_TABLE}" not in lines or any(
        line.startswith(("#ERROR", "#INFO	Error", "#INFO	QUERY_STATUS=ERROR"))
        for line in lines
    ):
        raise ValueError("VizieR did not identify a successful AllWISE table.")
    data = csv.reader((line for line in lines if line.strip() and not line.startswith("#")), delimiter="	")
    if tuple(next(data, ())) != VIZIER_ALLWISE_COLUMNS:
        raise ValueError("Unexpected VizieR AllWISE columns.")
    if [v.strip() for v in next(data, ())][1:3] != ["deg", "deg"]:
        raise ValueError("Unexpected VizieR AllWISE position units.")
    if len(next(data, ())) != len(VIZIER_ALLWISE_COLUMNS):
        raise ValueError("Missing VizieR AllWISE table separator.")
    rows = []
    for values in data:
        row = dict(zip(VIZIER_ALLWISE_COLUMNS, (v.strip() for v in values), strict=True))
        native = EquatorialPosition(
            ra_deg=float(row["RAJ2000"]), dec_deg=float(row["DEJ2000"]), frame="FK5_J2000"
        )
        pos = transform(native, "ICRS")
        values_out: dict[str, JsonValue] = {
            "source_id": row["AllWISE"], "ra": pos.ra_deg, "dec": pos.dec_deg,
            "native_position": native.model_dump(mode="json"),
            "ph_qual": row["qph"], "cc_flags": row["ccf"], "ext_flg": row["ex"] or None,
        }
        for band in range(1, 5):
            mag, error = row[f"W{band}mag"], row[f"e_W{band}mag"]
            values_out[f"w{band}_mag"] = float(mag) if mag else None
            values_out[f"w{band}_error"] = float(error) if error else None
        rows.append(values_out)
    _wise(q, rows)
    return rows


async def vizier_allwise(q: ArchiveLookup) -> ArchiveEvidence:
    """Read the CDS AllWISE release mirror with an explicit column and row bound."""
    assert q.radius_arcsec is not None
    center = transform(q.position, "FK5_J2000")
    parameters = {
        "-source": VIZIER_ALLWISE_TABLE,
        "-c": f"{center.ra_deg} {center.dec_deg:+}",
        "-c.rs": str(q.radius_arcsec),
        "-out": ",".join(VIZIER_ALLWISE_COLUMNS),
        "-out.max": "501",
    }
    async with ArchiveHTTP(
        VIZIER_ALLWISE, HttpPolicy(retries=0, connect_seconds=4, read_seconds=8, total_seconds=10),
        accept_cookies=False,
    ) as client:
        raw = await client.get("/viz-bin/asu-tsv", parameters)
    rows = _vizier_wise_rows(q, raw)
    truncated = len(rows) > 500
    warnings = ["CDS VizieR AllWISE mirror; photometry and contamination flags are retained."]
    if truncated:
        warnings.append("VizieR AllWISE results truncated at 500 rows.")
    return ArchiveEvidence(
        lookup=q, route="native", operation=VIZIER_ALLWISE_TABLE,
        endpoint=VIZIER_ALLWISE + "/viz-bin/asu-tsv",
        records=rows[:500], warnings=warnings,
        status="partial" if truncated else "ok" if rows else "empty",
        retrieved_at=datetime.now(UTC), response_sha256=hashlib.sha256(raw).hexdigest(),
    )
