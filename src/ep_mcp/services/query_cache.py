"""In-memory single-flight cache owned by one public archive operation."""

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import Generic, TypeVar

from ep_mcp.models import Record

T = TypeVar("T", bound=Record)


class QueryCache(Generic[T]):
    """Share only identical in-flight calls. Keep isolated copies of usable results."""

    def __init__(self, ttl: float, clock: Callable[[], float] = monotonic):
        self.ttl = ttl
        self.clock = clock
        self.entries: OrderedDict[str, tuple[float, T, int]] = OrderedDict()
        self.pending: dict[str, asyncio.Task[T]] = {}
        self.waiters: dict[str, int] = {}

    async def get(
        self, key: str, fetch: Callable[[], Awaitable[T]], usable: Callable[[T], bool],
        *, short_ttl: float = 0, retain_briefly: Callable[[T], bool] | None = None,
    ) -> T:
        cached = self.entries.pop(key, None)
        if cached and cached[0] > self.clock():
            self.entries[key] = cached
            return cached[1].model_copy(deep=True)

        async def load() -> T:
            value = await fetch()
            ttl = self.ttl if usable(value) else (
                min(self.ttl, short_ttl) if retain_briefly is not None and retain_briefly(value) else 0
            )
            if ttl:
                size = len(value.model_dump_json().encode())
                if size <= 4_000_000:
                    self.entries[key] = (self.clock() + ttl, value, size)
                    while (
                        len(self.entries) > 32
                        or sum(v[2] for v in self.entries.values()) > 4_000_000
                    ):
                        self.entries.popitem(last=False)
            return value

        if key not in self.pending:
            self.pending[key] = asyncio.create_task(load())
            self.waiters[key] = 0
        task = self.pending[key]
        self.waiters[key] += 1
        try:
            result = await asyncio.shield(task)
            return result.model_copy(deep=True)
        finally:
            self.waiters[key] -= 1
            if not self.waiters[key]:
                del self.waiters[key], self.pending[key]
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
