"""Bounded probes of NASA's public Circulars search and its advertised next page."""

import os
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
import pytest


class SearchPage(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.next_href: str | None = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag != "a":
            return
        href = fields.get("href", "")
        path = urlsplit(href).path
        prefix = "/circulars/"
        if path.startswith(prefix) and path.removeprefix(prefix).isdigit():
            self.ids.append(path.removeprefix(prefix))
        if fields.get("aria-label") == "Next page":
            self.next_href = href


def fetch(client: httpx.Client, path: str) -> bytes:
    with client.stream("GET", path) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes(chunk_size=8192):
            assert len(body) + len(chunk) <= 150_000, "response exceeded byte budget"
            body.extend(chunk)
    return bytes(body)


@pytest.mark.skipif(os.getenv("EP_GCN_LIVE") != "1", reason="set EP_GCN_LIVE=1")
@pytest.mark.parametrize("mode", ["event", "date"])
def test_bounded_circular_discovery(mode: str) -> None:
    import json

    filters = (
        {"query": "EP250109a"}
        if mode == "event"
        else {"startDate": "2025-01-09", "endDate": "2025-01-11"}
    )
    params = {"view": "index", "limit": "1", **filters}
    path = "/circulars?" + urlencode({**params, "page": "1"})
    seen: set[str] = set()
    with httpx.Client(base_url="https://gcn.nasa.gov", timeout=15) as client:
        for number in (1, 2):
            page = SearchPage()
            page.feed(fetch(client, path).decode())
            (circular_id,) = page.ids
            assert circular_id not in seen
            seen.add(circular_id)
            record = json.loads(fetch(client, f"/circulars/{circular_id}.json"))
            if mode == "event":
                assert "ep250109a" in record["subject"].lower()
            else:
                submitted = datetime.fromtimestamp(record["createdOn"] / 1000, UTC)
                assert "2025-01-09" <= submitted.date().isoformat() <= "2025-01-11"
            truncated = page.next_href is not None
            print(f"{mode} page={number} id={circular_id} truncated={truncated}")
            assert truncated, "benchmark expects more matches after each bounded page"
            link = urlsplit(page.next_href)
            assert not link.scheme and not link.netloc and link.path == "/circulars"
            query = dict(parse_qsl(link.query))
            assert all(query.get(k) == v for k, v in params.items())
            assert query["page"] == str(number + 1)
            path = page.next_href
