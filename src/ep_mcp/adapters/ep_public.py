"""Anonymous, header-only checks of recognized EP references."""

import asyncio
from datetime import UTC, datetime
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Self

import httpx

from ep_mcp.models.observation import ProductField
from ep_mcp.models.product_validation import Availability, AvailabilityCheck
from ep_mcp.services.ep_products import TDIC_ORIGIN, parse_product_url

PREVIEW_MEDIA_TYPES = {"image/gif", "image/png", "image/jpeg", "image/webp"}
HEAD_OUTCOMES: dict[int, Availability] = {
    401: "inaccessible",
    403: "inaccessible",
    404: "not_found_or_inaccessible",
    405: "head_unsupported",
    410: "not_found_or_inaccessible",
    429: "rate_limited",
    451: "inaccessible",
    501: "head_unsupported",
}


class PublicEPProductProbe:
    """Use HEAD on the fixed EP origin with explicit deadlines and no credentials."""

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        self.synthetic = isinstance(transport, httpx.MockTransport)
        self._client = httpx.AsyncClient(
            base_url=TDIC_ORIGIN,
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=())),
            timeout=httpx.Timeout(6, connect=4),
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._client.aclose()

    async def check(self, field: ProductField, url: str) -> AvailabilityCheck:
        if parse_product_url(field, url) is None:
            raise ValueError("Expected a recognized EP preview or TA JSON reference.")
        media_types = (
            {"application/json"} if field == "ta_records_url" else PREVIEW_MEDIA_TYPES
        )
        code = None
        media = None
        availability: Availability
        try:
            async with asyncio.timeout(8):
                async with self._client.stream(
                    "HEAD", url, headers={"Accept": ", ".join(sorted(media_types))}
                ) as response:
                    code = response.status_code
                    media = (
                        response.headers.get("Content-Type", "")
                        .partition(";")[0]
                        .strip()
                        .lower()
                    )
                    if 200 <= code < 300 and code not in (204, 205):
                        availability = (
                            "available"
                            if media in media_types
                            else "unexpected_media_type"
                        )
                    elif code in (301, 302, 303, 307, 308):
                        availability = "redirected"
                    else:
                        availability = HEAD_OUTCOMES.get(code, "unavailable")
        except (TimeoutError, httpx.TimeoutException):
            availability = "timeout"
        except httpx.TransportError:
            availability = "unavailable"
        return AvailabilityCheck(
            status=availability,
            http_status=code,
            media_type=media[:128] if media else None,
            checked_at=datetime.now(UTC),
            synthetic=self.synthetic,
        )
