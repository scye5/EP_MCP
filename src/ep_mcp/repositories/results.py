"""Bounded process-local storage for detailed MCP results."""

from collections import OrderedDict
from uuid import uuid4

PREFIX = "ep://results/"


class ResultStore:
    def __init__(self, max_bytes: int = 16 * 1024 * 1024, capacity: int = 16):
        self.max_bytes = max_bytes
        self.capacity = capacity
        self._bytes = 0
        self._results: OrderedDict[str, tuple[str, int]] = OrderedDict()

    def save(self, payload: str) -> str | None:
        size = len(payload.encode("utf-8"))
        if size > self.max_bytes // 2:
            return None
        while (
            self._bytes + size > self.max_bytes or len(self._results) >= self.capacity
        ):
            _, (_, expired) = self._results.popitem(last=False)
            self._bytes -= expired
        snapshot_id = uuid4().hex
        self._results[snapshot_id] = (payload, size)
        self._bytes += size
        return snapshot_id

    def read(self, snapshot_id: str) -> str | None:
        entry = self._results.get(snapshot_id)
        if entry is None:
            return None
        self._results.move_to_end(snapshot_id)
        return entry[0]

    def contains(self, snapshot_id: str) -> bool:
        return snapshot_id in self._results

    def clear(self) -> None:
        self._results.clear()
        self._bytes = 0
