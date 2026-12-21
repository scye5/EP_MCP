"""Synthetic public-archive requests. No credentials or external connections."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from ep_mcp.models import Record
from ep_mcp.services.query_cache import QueryCache


class Reply(Record):
    rows: list[int]


def test_merge_expire_isolate():
    async def run():
        clock = [0.0]
        cache = QueryCache[Reply](5, lambda: clock[0])
        fetch = AsyncMock(return_value=Reply(rows=[1]))

        async def read(key="one"):
            return await cache.get(key, fetch, lambda r: bool(r.rows))

        a, b = await asyncio.gather(read(), read())
        a.rows.clear()
        assert b.rows == (await read()).rows == [1]
        fetch.assert_awaited_once()
        await read("other")
        clock[0] = 5.0
        await read()
        assert fetch.await_count == 3 and not cache.pending
        for _ in range(2):
            await cache.get("failed", fetch, lambda r: False)
        assert fetch.await_count == 5
        for i in range(35):
            await read(str(i))
        assert len(cache.entries) == 32

    asyncio.run(run())


def test_one_waiter_can_cancel_and_errors_are_retryable():
    async def run():
        cache = QueryCache[Reply](0)
        gate = asyncio.Event()
        calls = []

        async def fetch():
            calls.append(1)
            await gate.wait()
            return Reply(rows=[1])

        async def read():
            return await cache.get("q", fetch, lambda r: True)

        a, b = asyncio.create_task(read()), asyncio.create_task(read())
        await asyncio.sleep(0)
        a.cancel()
        with pytest.raises(asyncio.CancelledError):
            await a
        gate.set()
        assert (await b).rows == [1] and len(calls) == 1
        with pytest.raises(TimeoutError):
            await cache.get("q", AsyncMock(side_effect=TimeoutError), lambda r: True)
        await read()
        assert len(calls) == 2 and not cache.entries and not cache.pending

    asyncio.run(run())
