"""Bounded process-local storage for detailed MCP results."""

from collections import OrderedDict
from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha256
from math import ceil
from typing import TypedDict
from uuid import uuid4
from zlib import compress, decompress

PREFIX = "ep://results/"
PAGE_CHARS = 4000
CHUNK_BYTES = 12 * 1024
TRANSFER_PART_BYTES = 64 * 1024


@dataclass(frozen=True)
class _StoredResult:
    compressed: bytes
    uncompressed_bytes: int
    sha256: str
    compressed_sha256: str


class TransferMetadata(TypedDict):
    first_uri: str
    part_count: int
    compressed_bytes: int
    uncompressed_bytes: int
    sha256: str
    compressed_sha256: str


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
        self._results: OrderedDict[str, _StoredResult] = OrderedDict()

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
            self._bytes -= len(expired.compressed)
        snapshot_id = uuid4().hex
        self._results[snapshot_id] = _StoredResult(
            compressed, len(encoded), sha256(encoded).hexdigest(), sha256(compressed).hexdigest(),
        )
        self._bytes += size
        return snapshot_id

    def read(self, snapshot_id: str) -> str | None:
        entry = self._entry(snapshot_id)
        if entry is None:
            return None
        return decompress(entry.compressed).decode("utf-8")

    def _entry(self, snapshot_id: str) -> _StoredResult | None:
        entry = self._results.get(snapshot_id)
        if entry is not None:
            self._results.move_to_end(snapshot_id)
        return entry

    def chunk_count(self, snapshot_id: str) -> int:
        return ceil(len(self._results[snapshot_id].compressed) / CHUNK_BYTES)

    def transfer_metadata(self, snapshot_id: str) -> TransferMetadata:
        entry = self._results[snapshot_id]
        size = len(entry.compressed)
        return {
            "first_uri": f"{PREFIX}{snapshot_id}/transfer/1",
            "part_count": ceil(size / TRANSFER_PART_BYTES),
            "compressed_bytes": size,
            "uncompressed_bytes": entry.uncompressed_bytes,
            "sha256": entry.sha256,
            "compressed_sha256": entry.compressed_sha256,
        }

    def chunk(self, snapshot_id: str, index: int) -> dict[str, str | int | None] | None:
        return self._part(snapshot_id, index, CHUNK_BYTES, "chunks", "chunk")

    def transfer_part(self, snapshot_id: str, index: int) -> dict[str, str | int | None] | None:
        return self._part(snapshot_id, index, TRANSFER_PART_BYTES, "transfer", "part")

    def _part(
        self, snapshot_id: str, index: int, size: int, path: str, label: str,
    ) -> dict[str, str | int | None] | None:
        entry = self._entry(snapshot_id)
        if entry is None:
            return None
        count = ceil(len(entry.compressed) / size)
        if not 1 <= index <= count:
            raise ValueError(f"{label.capitalize()} is outside the result range.")
        start = (index - 1) * size
        return {
            "snapshot_id": snapshot_id,
            label: index,
            f"{label}_count": count,
            "encoding": "zlib+base64",
            "compressed_sha256": entry.compressed_sha256,
            "data": b64encode(entry.compressed[start : start + size]).decode("ascii"),
            "next_uri": f"{PREFIX}{snapshot_id}/{path}/{index + 1}" if index < count else None,
        }

    def contains(self, snapshot_id: str) -> bool:
        return snapshot_id in self._results

    def clear(self) -> None:
        self._results.clear()
        self._bytes = 0
