"""Bounded process-local storage for detailed MCP results."""

from collections import OrderedDict
from hashlib import sha256
from math import ceil
from uuid import uuid4
from zlib import compress, decompress

PREFIX = "ep://results/"
PAGE_CHARS = 4000


def page_count(payload: str) -> int:
    return max(1, ceil(len(payload) / PAGE_CHARS))


def result_page(payload: str, snapshot_id: str, page: int) -> dict[str, str | int | None]:
    """Return a lossless slice of the original JSON, indexed by Unicode code point."""
    count = page_count(payload)
    if not 1 <= page <= count:
        raise ValueError("Page is outside the result range.")
    start = (page - 1) * PAGE_CHARS
    return {
        "snapshot_id": snapshot_id,
        "page": page,
        "page_count": count,
        "sha256": sha256(payload.encode("utf-8")).hexdigest(),
        "text": payload[start : start + PAGE_CHARS],
        "next_uri": f"{PREFIX}{snapshot_id}/pages/{page + 1}" if page < count else None,
    }


class ResultStore:
    def __init__(
        self,
        max_bytes: int = 16 * 1024 * 1024,
        capacity: int = 16,
        *,
        max_result_bytes: int = 64 * 1024 * 1024,
    ):
        self.max_bytes = max_bytes
        self.capacity = capacity
        self.max_result_bytes = max_result_bytes
        self._bytes = 0
        self._results: OrderedDict[str, bytes] = OrderedDict()

    def save(self, payload: str) -> str | None:
        encoded = payload.encode("utf-8")
        if len(encoded) > self.max_result_bytes:
            return None
        compressed = compress(encoded, level=3)
        size = len(compressed)
        if size > self.max_bytes // 2:
            return None
        while (
            self._bytes + size > self.max_bytes or len(self._results) >= self.capacity
        ):
            _, expired = self._results.popitem(last=False)
            self._bytes -= len(expired)
        snapshot_id = uuid4().hex
        self._results[snapshot_id] = compressed
        self._bytes += size
        return snapshot_id

    def read(self, snapshot_id: str) -> str | None:
        entry = self._results.get(snapshot_id)
        if entry is None:
            return None
        self._results.move_to_end(snapshot_id)
        return decompress(entry).decode("utf-8")

    def contains(self, snapshot_id: str) -> bool:
        return snapshot_id in self._results

    def clear(self) -> None:
        self._results.clear()
        self._bytes = 0
