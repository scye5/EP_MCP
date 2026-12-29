"""Prefer complete NADC catalogue cones, keeping the native client as fallback."""

import asyncio
import hashlib
import ipaddress
import json
import os
import ssl
import subprocess
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent
from pydantic import JsonValue

from ep_mcp.models import Localization, Provenance, ProviderOutcome
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    EquatorialPosition,
)
from ep_mcp.services.coordinates import radius_in, separation_arcsec, transform

URL = "https://nadc.china-vo.org/ai/mcp"
HOST = "nadc.china-vo.org"
TOOL = "query_counterpart_candidates"
Search = Callable[[Cone], Awaitable[ArchiveQueryResult[Counterpart]]]


def failure_reason(exc: BaseException) -> str:
    """Classify nested SDK failures without exposing request or response content."""
    pending = [exc]
    seen: set[int] = set()
    tls_failure = False
    transport_failure: str | None = None
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ssl.SSLCertVerificationError):
            if current.verify_code == 10:
                return "TLS certificate expired"
            tls_failure = True
        elif (
            isinstance(current, httpx.ConnectError)
            and "CERTIFICATE_VERIFY_FAILED" in str(current)
        ):
            if "certificate has expired" in str(current):
                return "TLS certificate expired"
            tls_failure = True
        elif isinstance(current, (TimeoutError, httpx.TransportError)):
            transport_failure = type(current).__name__
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)
    return "TLS certificate verification failed" if tls_failure else transport_failure or type(exc).__name__


def public_dns_address() -> str:
    """Resolve the fixed public host through DNS, independently of /etc/hosts."""
    answer = subprocess.run(
        ["dig", "+time=2", "+tries=1", "+short", HOST, "A"],
        check=True, capture_output=True, text=True, timeout=5,
    )
    for line in answer.stdout.splitlines():
        try:
            address = ipaddress.IPv4Address(line.strip())
        except ValueError:
            continue
        if address.is_global and not address.is_multicast:
            return str(address)
    raise ValueError("NADC DNS returned no public IPv4 address")


class PublicDNSTransport(httpx.AsyncHTTPTransport):
    """Pin a single HTTPS origin to its DNS result for this MCP session."""

    def __init__(self, address: str) -> None:
        super().__init__(verify=True, trust_env=False)
        self.address = address

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if (request.url.scheme, request.url.host, request.url.port) != ("https", HOST, None):
            raise ValueError("Unexpected NADC origin")
        headers = request.headers.copy()
        headers["Host"] = HOST
        routed = httpx.Request(
            request.method, request.url.copy_with(host=self.address),
            headers=headers, stream=request.stream,
            extensions={**request.extensions, "sni_hostname": HOST},
        )
        return await super().handle_async_request(routed)


async def _request(args: dict[str, JsonValue], tool: str = TOOL) -> str:
    if os.getenv("EP_NADC_PUBLIC_DNS", "false").lower() in ("1", "true"):
        address = await asyncio.to_thread(public_dns_address)
        async with httpx.AsyncClient(
            transport=PublicDNSTransport(address), trust_env=False,
            timeout=httpx.Timeout(15, connect=5),
        ) as client:
            return await _session_request(args, tool, client)
    return await _session_request(args, tool)


async def _session_request(
    args: dict[str, JsonValue], tool: str, client: httpx.AsyncClient | None = None
) -> str:
    async with streamable_http_client(URL, http_client=client) as (reader, writer, _):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.call_tool(tool, args)
            if result.isError or len(result.content) != 1:
                raise ValueError("NADC tool failure")
            block = result.content[0]
            if not isinstance(block, TextContent) or len(block.text) > 4_000_000:
                raise ValueError("Unexpected NADC payload")
            return block.text


def _parse(
    text: str, region: Cone, provider: str, limit: int, args: dict[str, JsonValue]
) -> ArchiveQueryResult[Counterpart]:
    catalog = "gaia_dr3" if provider == "Gaia" else provider.lower()
    response = json.loads(text, parse_constant=str)
    data = response["data"]
    rows = data["candidates_by_catalog"][catalog]
    state = data["catalog_status"][catalog]
    partial_gaia = provider == "Gaia" and state["completeness"] == "possibly_truncated"
    if (
        response["status"] != "ok"
        or response["errors"]
        or (response["warnings"] and not partial_gaia)
        or any(response["query"][key] != value for key, value in args.items())
        or any(response["units"][key] != "deg" for key in ("ra_deg", "dec_deg"))
        or response["units"]["radius_arcsec"] != "arcsec"
        or response["units"]["redshift"] != "dimensionless"
        or (data["all_requested_catalogs_complete"] is not True and not partial_gaia)
        or state["status"] != "ok"
        or (state["completeness"] != "complete" and not partial_gaia)
        or state["upstream_truncated"] is not False
        or not 0 < len(rows) <= limit
        or len(rows) != state["count"]
        or len(rows) != data["candidate_count"]
        or (len(rows) >= state["known_result_cap"] and not partial_gaia)
    ):
        raise ValueError("Unconfirmed NADC result")
    digest = hashlib.sha256(text.encode()).hexdigest()
    path = f"data.candidates_by_catalog.{catalog}"
    evidence = Provenance(
        provider=provider,
        evidence_id="sha256:" + digest,
        record_id=TOOL,
        source_url=URL,
        retrieved_at=datetime.now(UTC),
        response_sha256=digest,
        field_locator=path,
        extraction_method=f"NADC MCP {TOOL}",
    )
    items = []
    for index, row in enumerate(rows):
        if (
            row["catalog"] != catalog
            or not isinstance(row["raw"], dict)
            or not isinstance(row["candidate_id"], str)
            or not row["candidate_id"].strip()
        ):
            raise ValueError("Unexpected catalogue")
        pos = EquatorialPosition(
            ra_deg=row["ra_deg"], dec_deg=row["dec_deg"], frame="ICRS"
        )
        distance = separation_arcsec(pos, region.center)
        if distance > radius_in(region, "arcsec"):
            raise ValueError("Outside requested cone")
        items.append(
            Counterpart(
                name=f"Gaia DR3 {row['candidate_id']}" if provider == "Gaia" else row["candidate_id"],
                object_type=row["object_type"],
                redshift=row["redshift"] if provider == "NED" else None,
                redshift_flag=row["raw"].get("redshift flag") or None,
                localization=Localization(
                    ra_deg=pos.ra_deg,
                    dec_deg=pos.dec_deg,
                    original={"unit": "deg", "frame": "ICRS", "frame_assumed": True},
                ),
                separation_arcsec=distance,
                original=row["raw"],
                provenance=[
                    evidence.model_copy(
                        update={
                            "record_id": row["candidate_id"],
                            "field_locator": f"{path}[{index}]",
                        }
                    )
                ],
            )
        )
    return ArchiveQueryResult[Counterpart](
        request_id=str(uuid4()),
        endpoint=URL,
        query_limit=limit,
        outcome=ProviderOutcome(
            provider=provider,
            operation="cone_search",
            status="partial" if provider == "Gaia" else "ok",
            release="DR3" if provider == "Gaia" else None,
            query={
                "region": region.model_dump(mode="json"),
                "tool": TOOL,
                "arguments": args,
                "catalog_status": state,
                "assumed_frame": "ICRS",
            },
        ),
        items=items,
        truncated=partial_gaia,
        warnings=("NADC Gaia projection lacks verified epoch and motion metadata; native Gaia preferred.",) if provider == "Gaia" else (),
        evidence=(evidence,),
    )


def prefer_nadc(
    provider: Literal["SIMBAD", "NED", "Gaia"], native: Search, limit: int, timeout: float
) -> Search:
    """Reserve most of the shared archive deadline for direct access."""
    nadc_timeout = min(15, timeout / 3)

    async def search(region: Cone) -> ArchiveQueryResult[Counterpart]:
        radius = radius_in(region, "arcsec")
        if radius > 3600:
            return await native(region)
        center = (
            transform(region.center, "ICRS")
            if region.center.frame != "ICRS"
            else region.center
        )
        args: dict[str, JsonValue] = {
            "ra_deg": center.ra_deg,
            "dec_deg": center.dec_deg,
            "radius_arcsec": radius,
            "catalogs": ["gaia_dr3" if provider == "Gaia" else provider.lower()],
        }
        try:
            async with asyncio.timeout(nadc_timeout):
                payload = await _request(args)
            result = _parse(payload, region, provider, limit, args)
            if provider != "Gaia":
                return result
            native_result = await native(region)
            if native_result.items or native_result.outcome.status == "empty":
                return native_result
            result.warnings += ("Native Gaia unavailable; NADC returned limited astrometric evidence.",)
            result.evidence += native_result.evidence
            return result
        except Exception as exc:
            # SDK task groups wrap transport errors. Never expose upstream text.
            reason = failure_reason(exc)
        result = await native(region)
        result.warnings += (f"NADC {provider} fallback to native ({reason})",)
        return result

    return search
