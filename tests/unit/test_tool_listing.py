"""Tool discovery pagination uses the SDK wire protocol and preserves default listings."""

import asyncio

from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session

from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server
from ep_mcp.tools.runtime import TOOL_PAGE_META, TOOL_PAGE_SIZE


def test_bounded_tool_listing_is_opt_in():
    async def run():
        async with (
            open_server(ServerConfig(ep_mode="offline", archive_mode="offline")) as server,
            create_connected_server_and_client_session(server) as client,
        ):
            full = await client.list_tools()
            assert full.nextCursor is None and len(full.tools) > TOOL_PAGE_SIZE
            page = await client.send_request(
                types.ClientRequest(types.ListToolsRequest(params=types.PaginatedRequestParams(
                    _meta=types.RequestParams.Meta.model_validate({TOOL_PAGE_META: True})
                ))),
                types.ListToolsResult,
            )
            collected = []
            while True:
                assert 0 < len(page.tools) <= TOOL_PAGE_SIZE
                collected.extend(page.tools)
                if page.nextCursor is None:
                    break
                page = await client.list_tools(cursor=page.nextCursor)
            assert collected == full.tools

    asyncio.run(run())

