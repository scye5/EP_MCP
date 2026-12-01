"""Release-scoped cache keys and a bounded, process-local TTL backend."""

import hashlib
import json
import time
from collections import OrderedDict
from collections.abc import Callable
from threading import Lock
from typing import Annotated, Protocol

from pydantic import Field, JsonValue

from ep_mcp.models import Positive, Record, Text


class CacheKey(Record):
    provider: Text
    operation: Text
    release: Text | None
    # Supply the complete canonical query, including region, time and scientific options.
    query: dict[str, JsonValue]

    def digest(self) -> str:
        data = json.dumps(self.model_dump(mode="json"), sort_keys=True, allow_nan=False)
        return hashlib.sha256(data.encode()).hexdigest()


class CacheError(Exception):
    """A cache backend failure, distinct from a missing or expired entry."""


class ArchiveCache(Protocol):
    """Backends return None for misses and raise CacheError for storage failures."""

    def get(self, key: CacheKey) -> bytes | None: ...
    def put(self, key: CacheKey, value: bytes) -> None: ...


class CachePolicy(Record):
    ttl_seconds: Positive = 300
    max_entries: Annotated[int, Field(ge=0)] = 128


class MemoryCache:
    def __init__(
        self, policy: CachePolicy, *, clock: Callable[[], float] = time.monotonic
    ):
        self.policy, self.clock = policy, clock
        self._entries: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: CacheKey) -> bytes | None:
        digest = key.digest()
        with self._lock:
            entry = self._entries.get(digest)
            if entry is None:
                return None
            if self.clock() >= entry[0]:
                del self._entries[digest]
                return None
            self._entries.move_to_end(digest)
            return entry[1]

    def put(self, key: CacheKey, value: bytes) -> None:
        digest = key.digest()
        with self._lock:
            self._entries[digest] = self.clock() + self.policy.ttl_seconds, value
            self._entries.move_to_end(digest)
            if len(self._entries) > self.policy.max_entries:
                self._entries.popitem(last=False)


def cached_read(
    cache: ArchiveCache, key: CacheKey, warnings: list[str]
) -> bytes | None:
    """Allow a fresh query after a cache failure, retaining a diagnostic."""
    try:
        return cache.get(key)
    except CacheError:
        warnings.append("cache read unavailable")
        return None


def cached_write(
    cache: ArchiveCache, key: CacheKey, value: bytes, warnings: list[str]
) -> None:
    try:
        cache.put(key, value)
    except CacheError:
        warnings.append("cache write unavailable")
