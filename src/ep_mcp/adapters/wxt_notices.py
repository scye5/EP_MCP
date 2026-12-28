"""Read an authorized bounded JSON-lines capture of published WXT GCN notices."""

import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ep_mcp.models import Epoch, Localization, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    EquatorialPosition,
    EventRecord,
    ProviderCapabilities,
    TimeWindow,
)

from ep_mcp.models.ep_alerts_plans import AlertSignificanceThreshold
from ep_mcp.services.coordinates import radius_in, separation_arcsec

SCHEMA = "https://gcn.nasa.gov/schema/v7.3.0/gcn/notices/einstein_probe/wxt/alert.schema.json"


def _finite_json_number(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("Nonfinite notice number.")
    return value


SCHEMA_VERSIONS = ("v4.1.0", "v7.3.0", "v7.4.0")
SUPPORTED_SCHEMAS = {SCHEMA.replace("/v7.3.0/", f"/{version}/") for version in SCHEMA_VERSIONS}
SNR_METRICS = {"image_snr", "rate_snr"}


class WxtNoticeSnapshot:
    """Snapshot scope and fixture status are explicit. Each line is a separate revision."""

    def __init__(self, path: Path, *, synthetic: bool):
        self.path = path
        self.synthetic = synthetic

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider="GCN EP/WXT snapshot",
            operations=("search_events",),
            limitations=(
                f"Local JSONL capture, {', '.join(SCHEMA_VERSIONS)}; at most 1 MiB and 1000 lines",
            ),
        )

    async def search_events(
        self,
        window: TimeWindow | None = None,
        *,
        name: str | None = None,
        cursor: str | None = None,
        cone: Cone | None = None,
        significance: AlertSignificanceThreshold | None = None,
    ) -> ArchiveQueryResult[EventRecord]:
        result = ArchiveQueryResult[EventRecord](
            request_id=str(uuid4()),
            outcome=ProviderOutcome(
                provider=self.capabilities().provider,
                operation="search_events",
                status="invalid_input",
                query={
                    "window": window.model_dump(mode="json") if window else None,
                    "id": name,
                    "cone": cone.model_dump(mode="json") if cone else None,
                    "significance": significance.model_dump(mode="json")
                    if significance
                    else None,
                    "snapshot": self.path.name,
                    "synthetic": self.synthetic,
                },
            ),
        )
        if cursor or (
            window is None and not name and cone is None and significance is None
        ):
            result.outcome.detail = (
                "supply a trigger window, exact ID, cone or SNR threshold; no cursor"
            )
            return result
        if significance and (
            significance.metric not in SNR_METRICS
            or significance.unit not in (None, "dimensionless")
            or not math.isfinite(significance.minimum)
        ):
            result.outcome.detail = (
                "Use a finite image_snr or rate_snr threshold in dimensionless units."
            )
            return result
        warnings = []
        missing_filter_fields = 0
        radius = radius_in(cone, "arcsec") if cone else None
        try:
            with self.path.open("rb") as stream:
                data = stream.read(1048577)
            lines = data.splitlines()
            if len(data) > 1048576 or len(lines) > 1000:
                raise ValueError("snapshot exceeds input budget")
        except (ValueError, OSError):
            result.outcome.status = "unavailable"
            result.outcome.detail = (
                "Configured WXT snapshot is unreadable or exceeds the capture budget."
            )
            return result
        for number, line in enumerate(lines, 1):
            try:
                obj = json.loads(
                    line,
                    parse_float=_finite_json_number,
                    parse_constant=_finite_json_number,
                )
                if (
                    not isinstance(obj, dict)
                    or obj.get("$schema") not in SUPPORTED_SCHEMAS
                ):
                    raise ValueError("unsupported notice schema")
                ids = obj["id"]
                if (
                    not isinstance(ids, list)
                    or not ids
                    or not all(isinstance(i, str) and i for i in ids)
                ):
                    raise ValueError("invalid notice identifiers")
                stamp = datetime.fromisoformat(obj["trigger_time"])
                if stamp.tzinfo is None:
                    raise ValueError("trigger time lacks UTC offset")
                if (window and not window.start <= stamp <= window.end) or (
                    name and name not in ids
                ):
                    continue
                loc = None
                if "ra" in obj and "dec" in obj:
                    if any(type(obj[key]) not in (int, float) for key in ("ra", "dec")):
                        raise ValueError("invalid position")
                    error = obj.get("ra_dec_error")
                    if isinstance(error, list) and not (
                        1 <= len(error) <= 3
                        and all(type(v) in (int, float) for v in error)
                    ):
                        raise ValueError("invalid reported ellipse")
                    if error is not None and type(error) not in (int, float, list):
                        raise ValueError("invalid uncertainty")
                    if isinstance(error, (int, float)) and error < 0:
                        raise ValueError("negative error radius")
                    if isinstance(error, list) and any(v < 0 for v in error[:2]):
                        raise ValueError("negative ellipse axis")
                    loc = Localization(
                        ra_deg=obj["ra"],
                        dec_deg=obj["dec"],
                        radius_arcsec=error * 3600
                        if isinstance(error, (float, int)) and error > 0
                        else None,
                        confidence=obj.get("containment_probability", 0.9)
                        if error is not None
                        else None,
                        original={
                            "frame": "ICRS",
                            "ra_dec_error_deg": error,
                            "confidence_source": "reported"
                            if "containment_probability" in obj
                            else "schema default",
                            "systematic_included": obj.get(
                                "systematic_included", False
                            ),
                            "schema": obj["$schema"],
                        },
                    )
                if cone and radius is not None:
                    if loc is None:
                        missing_filter_fields += 1
                        continue
                    point = EquatorialPosition(
                        ra_deg=loc.ra_deg, dec_deg=loc.dec_deg, frame="ICRS"
                    )
                    if separation_arcsec(cone.center, point) > radius:
                        continue
                if significance:
                    snr = obj.get(significance.metric)
                    if type(snr) not in (float, int) or not math.isfinite(snr):
                        missing_filter_fields += 1
                        continue
                    if snr < significance.minimum:
                        continue
                digest = hashlib.sha256(line).hexdigest()
                evidence = Provenance(
                    provider=self.capabilities().provider,
                    record_id=ids[0],
                    evidence_id=f"sha256:{digest}",
                    response_sha256=digest,
                    source_url="https://gcn.nasa.gov/missions/einstein-probe",
                    retrieved_at=datetime.now(UTC),
                    field_locator=f"{self.path.name} line {number}",
                    extraction_method="synthetic JSONL fixture"
                    if self.synthetic
                    else "local GCN JSONL capture",
                )
                result.items.append(
                    EventRecord(
                        name=ids[0],
                        event_type="EP/WXT alert",
                        epoch=Epoch(
                            value=stamp.astimezone(UTC).isoformat(),
                            format="iso",
                            scale="UTC",
                        ),
                        localization=loc,
                        original=obj,
                        qualification="Synthetic fixture"
                        if self.synthetic
                        else "Captured notice",
                        provenance=[evidence],
                    )
                )
            except (ValueError, KeyError, TypeError, OverflowError):
                warnings.append(f"Line {number}: invalid or unsupported WXT Notice.")
        if missing_filter_fields:
            warnings.append(
                f"{missing_filter_fields} notice(s) lacked usable position or requested SNR."
            )
        result.warnings = tuple(warnings)
        result.outcome.status = (
            "partial" if warnings else ("ok" if result.items else "empty")
        )
        return result
