"""Session-only mode changes. Never accept credentials, paths or provider URLs as inputs."""

import asyncio
import hashlib
import json
import re
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass
from typing import Literal, Protocol, Self

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.shared.exceptions import McpError
from pydantic import AnyUrl, Field, ValidationError

from ep_mcp.access_audit import AuditSession
from ep_mcp.adapters.ep_auth import EPCredential
from ep_mcp.adapters.http import HttpPolicy
from ep_mcp.adapters.live_ep import AuthenticatedTDIC, LiveEPError, live_ep_availability
from ep_mcp.config import ConfigurationError, ServerConfig
from ep_mcp.models import Record
from ep_mcp.models.ep_api import CandidateQuery
from ep_mcp.tools.registration import TOOL_GROUPS, ScienceTools
from ep_mcp.tools.schemas import TOOL_ERROR_STATUSES

Mode = Literal["live", "offline"]
Pair = tuple[str, str, bool]
WXT = ("WXT_ACCESS", "TA_TOOLS")
FXT = ("FXT_ACCESS", "FXT_VIEW")
TOOL_PAGE_META = "bao.ac.cn/ep-tool-pages"
TOOL_OUTPUT_META = "bao.ac.cn/ep-tool-output-schemas"
TOOL_PAGE_SIZE = 4


def tool_listing(
    tools: list[types.Tool],
    request: types.ListToolsRequest | None,
    *,
    discovery_tools: list[types.Tool] | None = None,
) -> list[types.Tool] | types.ListToolsResult:
    """Serve compact public discovery with optional output schemas and paging."""
    params = request.params if request is not None else None
    cursor = params.cursor if params is not None else None
    meta = params.meta.model_dump() if params is not None and params.meta is not None else {}
    prefix = "ep-tools"
    if discovery_tools is not None:
        full = (
            meta.get(TOOL_OUTPUT_META) is True
            or (cursor is not None and cursor.startswith("ep-tools-full:"))
        )
        if full:
            prefix = "ep-tools-full"
        else:
            tools = discovery_tools
    if cursor is None and meta.get(TOOL_PAGE_META) is not True:
        return tools
    fingerprint = hashlib.sha256(
        "\n".join(tool.model_dump_json() for tool in tools).encode()
    ).hexdigest()[:24]
    start = 0
    if cursor is not None:
        match = re.fullmatch(rf"{prefix}:([0-9a-f]{{24}}):([0-9]{{1,6}})", cursor)
        if (
            match is None or match[1] != fingerprint
            or not TOOL_PAGE_SIZE <= int(match[2]) < len(tools)
            or int(match[2]) % TOOL_PAGE_SIZE
        ):
            raise McpError(types.ErrorData(
                code=types.INVALID_PARAMS, message="Tool cursor invalid or listing changed."
            ))
        start = int(match[2])
    end = start + TOOL_PAGE_SIZE
    return types.ListToolsResult(
        tools=tools[start:end],
        nextCursor=f"{prefix}:{fingerprint}:{end}" if end < len(tools) else None,
    )


class Reset(Record):
    clear_cache: bool | None = Field(
        default=None,
        description=(
            "Ask the user before switching. True deletes the departing mode's cache and results, "
            "false keeps them isolated until returning to the same modes. Omit for a confirmation prompt."
        ),
    )


class Change(Reset):
    ep_mode: Mode | None = None
    archive_mode: Mode | None = None
    window: CandidateQuery | None = Field(
        default=None,
        description=(
            "For live EP without an administrator window, supply start and end with timezone, "
            "up to three days. A retained snapshot uses its original window."
        ),
    )


COMMANDS = {
    "get_runtime_config": (
        Record,
        "Read this session's modes, administrator defaults, snapshot and verified permissions.",
    ),
    "set_runtime_config": (
        Change,
        "Change modes for this session only. Ask whether to clear the current cache first.",
    ),
    "reset_runtime_config": (
        Reset,
        "Restore this session's administrator defaults. Ask whether to clear the current cache first.",
    ),
}


class Factory(Protocol):
    def __call__(
        self,
        config: ServerConfig,
        *,
        credential: EPCredential | None,
        invalid_local_secret: bool,
    ) -> AbstractAsyncContextManager[ScienceTools]: ...


def pair(config: ServerConfig) -> Pair:
    return config.ep_mode, config.archive_mode, config.ep_mode == "live" and config.ep_query is not None


def modes(config: ServerConfig) -> dict[str, str]:
    return {"ep_mode": config.ep_mode, "archive_mode": config.archive_mode}


@dataclass
class Slot:
    config: ServerConfig
    tools: ScienceTools
    stack: AsyncExitStack

    async def close(self) -> None:
        with anyio.CancelScope(shield=True):
            await self.stack.aclose()


class SessionRuntime:
    """Serialize switch, resource read and science call within one MCP session."""

    def __init__(
        self,
        config: ServerConfig,
        credential: EPCredential | None,
        invalid_local_secret: bool,
        factory: Factory,
    ):
        self.default = config
        self.credential = (
            credential
            if config.transport == "stdio" or config.http_allow_live_ep
            else None
        )
        self.invalid = invalid_local_secret
        self.oauth_origin: str | None = None
        self.factory = factory
        self.lock = asyncio.Lock()
        self.slots: dict[Pair, Slot] = {}
        self.current: Slot

    async def _open(self, config: ServerConfig) -> Slot:
        async with AsyncExitStack() as stack:
            tools = await stack.enter_async_context(
                self.factory(
                    config,
                    credential=self.credential,
                    invalid_local_secret=self.invalid,
                )
            )
            return Slot(config, tools, stack.pop_all())

    async def __aenter__(self) -> Self:
        self.current = await self._open(self.default)
        self.slots[pair(self.default)] = self.current
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def close(self) -> None:
        async with AsyncExitStack() as cleanup:
            for slot in self.slots.values():
                cleanup.push_async_callback(slot.close)
            self.slots.clear()

    async def _permissions(self) -> tuple[str, frozenset[str]]:
        if self.credential is None:
            return (
                "invalid_credential" if self.invalid else "missing_credential"
            ), frozenset()
        binding = self.credential.binding_permissions
        permissions = tuple(role for role in WXT + FXT if binding is None or role in binding)
        try:
            async with AuthenticatedTDIC(
                self.credential.token,
                permissions=permissions,
                denial_message="TDIC access denied.",
                expires_at=self.credential.expires_at,
                policy=HttpPolicy(total_seconds=10, max_bytes=65536, retries=0),
            ) as auth:
                auth.pin_account(self.credential.account_id)
                await auth.revalidate()
                return "available", auth.granted
        except LiveEPError as exc:
            return live_ep_availability(exc), frozenset()

    def _reply(self, status: str, **fields: object) -> types.CallToolResult:
        cfg = self.current.config
        data = dict(
            status=status,
            **modes(cfg),
            defaults=modes(self.default),
            local_snapshot=cfg.offline_record_path is not None,
            live_snapshot=self.current.tools.live is not None
            and self.current.tools.live.state == "available",
            retained_modes=[
                modes(s.config) for s in self.slots.values() if s is not self.current
            ],
            **fields,
        )
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text", text=json.dumps(data, ensure_ascii=False)
                )
            ],
            structuredContent=data,
            isError=status in TOOL_ERROR_STATUSES,
        )

    async def _control(
        self, name: str, arguments: dict[str, object]
    ) -> types.CallToolResult:
        try:
            command = COMMANDS[name][0].model_validate_json(
                json.dumps(arguments), strict=True
            )
        except (ValidationError, ValueError, TypeError):
            return self._reply(
                "invalid_input",
                message="Only offline/live and the documented fields are allowed.",
            )
        current = self.current.config
        if name == "get_runtime_config":
            state, grants = await self._permissions()
            return self._reply(
                "ok",
                tdic_status=state,
                permissions=sorted(grants),
                available_ep_modes=["offline", "live"]
                if grants.intersection(WXT) or (current.personal_http and grants)
                else ["offline"],
                **(
                    {"tdic_authorization": {
                        "transport": "streamable-http",
                        "method": "oauth",
                        "mcp_url": self.oauth_origin + "/mcp",
                        "protected_mcp_url": self.oauth_origin + "/mcp/tdic",
                    }}
                    if self.oauth_origin and self.credential is None else {}
                ),
                available_archive_modes=["offline", "live"],
                window=current.ep_query.model_dump(mode="json")
                if current.ep_query
                else None,
                coverage_mode=current.coverage_mode,
                product_mode=current.product_mode,
                observation_mode=current.observation_mode,
            )
        assert isinstance(command, Reset)
        if isinstance(command, Change):
            if not (command.ep_mode or command.archive_mode):
                return self._reply(
                    "invalid_input", message="Specify ep_mode or archive_mode."
                )
            ep = command.ep_mode or current.ep_mode
            archive = command.archive_mode or current.archive_mode
            if command.window and (
                ep != "live"
                or self.default.ep_query
                and command.window != self.default.ep_query
            ):
                return self._reply(
                    "invalid_input",
                    message="Window must match the administrator's live EP scope.",
                )
            if ep == "live" and not self.credential:
                return self._reply(
                    "denied", message="An authorized TDIC binding is required."
                )
            snapshot = self.slots.get((ep, archive, True))
            query = self.default.ep_query
            if ep == "live":
                query = (
                    command.window
                    or (snapshot.config.ep_query if snapshot else current.ep_query)
                    or query
                )
                if query is None and not self.default.personal_http:
                    return self._reply(
                        "window_required",
                        message="Provide an authorized start/end window of at most three days.",
                    )
                if snapshot and snapshot.config.ep_query != query:
                    return self._reply(
                        "invalid_input",
                        message="Clear the previous live mode before changing its window.",
                    )
            changes: dict[str, object] = dict(
                ep_mode=ep, archive_mode=archive, ep_query=query
            )
            if archive == "offline":
                changes.update(
                    ep_coverage_mode="offline",
                    ep_product_mode="offline",
                    ep_alerts_live=False,
                )
                if ep == "offline":
                    changes.update(ep_observation_mode="offline")
            if ep == "offline" and self.default.ep_mode == "live":
                changes.update(
                    ep_candidate_discovery_live=False,
                    ep_observation_mode=None if self.default.personal_http else "offline",
                )
            try:
                target = ServerConfig.model_validate(
                    {**self.default.model_dump(), **changes}
                )
            except ValidationError:
                return self._reply(
                    "denied", message="The deployment does not permit this combination."
                )
        else:
            target = self.default
        if pair(target) == pair(current):
            return self._reply("unchanged")
        if command.clear_cache is None:
            return self._reply(
                "confirmation_required",
                requested=modes(target),
                question="是否清理当前模式的缓存和结果？选择保留时，仅切回原模式后可用。",
                message="Ask the user, then repeat with clear_cache true or false. No change yet.",
            )
        needs_snapshot = target.ep_mode == "live" and target.ep_query is not None
        if target.ep_mode == "live":
            state, grants = await self._permissions()
            if not grants or (needs_snapshot and not grants.intersection(WXT)):
                return self._reply(
                    "denied",
                    tdic_status=state,
                    message="Verified WXT access is required for a snapshot." if needs_snapshot
                    else "Verified TDIC access is required.",
                )
        selected = self.slots.get(pair(target))
        if selected and needs_snapshot and selected.tools.live is None:
            return self._reply("unavailable", message="Live snapshot unavailable. Reconnect to retry.")
        try:
            if selected is None:
                selected = await self._open(target)
                if needs_snapshot and selected.tools.live is None:
                    await selected.close()
                    return self._reply(
                        "unavailable",
                        message="Could not load the authorized live snapshot.",
                    )
            elif selected.tools.live:
                await selected.tools.live.authorize()
        except (ConfigurationError, LiveEPError, OSError, TimeoutError):
            return self._reply(
                "unavailable",
                message="Target providers unavailable. Current modes retained.",
            )
        previous = self.current
        self.current = selected
        self.slots[pair(target)] = selected
        if command.clear_cache:
            del self.slots[pair(current)]
            await previous.close()
        return self._reply(
            "ok", previous=modes(current), cache_cleared=command.clear_cache
        )

    def register(
        self, server: Server[object, types.ClientRequest], *, audit: AuditSession | None = None,
        oauth_origin: str | None = None,
    ) -> None:
        self.oauth_origin = oauth_origin
        controls = [
            types.Tool(
                name=name,
                description=description,
                inputSchema=model.model_json_schema(),
                annotations=types.ToolAnnotations(
                    readOnlyHint=name == "get_runtime_config",
                    destructiveHint=name != "get_runtime_config",
                ),
            )
            for name, (model, description) in COMMANDS.items()
        ]

        @server.list_tools()  # type: ignore[no-untyped-call, untyped-decorator]
        async def list_tools(request: types.ListToolsRequest) -> list[types.Tool] | types.ListToolsResult:
            tools = self.current.tools
            if audit is not None:
                audit.record("tdic_discovery", operation="tools/list", outcome="requested")
            return tool_listing(
                tools.definitions + controls,
                request,
                discovery_tools=(tools.discovery_definitions + controls
                                 if tools.discovery_definitions is not None else None),
            )

        @server.call_tool(validate_input=False)  # type: ignore[untyped-decorator]
        async def call_tool(
            name: str, arguments: dict[str, object]
        ) -> types.CallToolResult:
            async with self.lock:
                if name in COMMANDS:
                    result = await self._control(name, arguments)
                else:
                    result = await self.current.tools.call(name, arguments)
                if audit is not None:
                    known = name in COMMANDS or any(
                        tool.name == name for tool in self.current.tools.definitions
                    )
                    operation = name if known else "unpublished_tool"
                    group = TOOL_GROUPS.get(name)
                    action = arguments.get("action")
                    if known and group is not None and isinstance(action, str) and action in group.actions:
                        operation += f"/{action}"
                    outcome = (result.structuredContent or {}).get("status")
                    if not isinstance(outcome, str) or outcome not in (
                        "ok", "empty", "partial", "unavailable", "invalid_input",
                        "error", "denied", "confirmation_required", "window_required", "unchanged",
                    ):
                        outcome = "error" if result.isError else "ok"
                    audit.record("tdic_tool_call", operation=operation, outcome=outcome)
                return result

        server.list_resources()(self.current.tools.resources)  # type: ignore[no-untyped-call]
        server.list_resource_templates()(self.current.tools.templates)  # type: ignore[no-untyped-call]

        @server.read_resource()  # type: ignore[no-untyped-call, untyped-decorator]
        async def read_resource(uri: AnyUrl) -> list[ReadResourceContents]:
            async with self.lock:
                try:
                    result = await self.current.tools.read(uri)
                except McpError:
                    if audit is not None:
                        audit.record("tdic_resource_read", operation="resources/read", outcome="denied")
                    raise
                if audit is not None:
                    audit.record("tdic_resource_read", operation="resources/read", outcome="ok")
                return result
