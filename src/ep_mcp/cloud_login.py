"""Explicit local delegation of a TDIC token to a trusted HTTPS deployment."""

import getpass
import hashlib
import re
import sys
import warnings

import httpx

from ep_mcp.adapters.tdic_login import load_session
from ep_mcp.config import ServerConfig


def exchange(
    origin: str, key: str, *, bind: bool, transport: httpx.BaseTransport | None = None
) -> int:
    """Use direct TLS, a fixed path and no redirects, cookies or ambient proxy."""
    url = ServerConfig.validate_proxy_origins((origin,))[0] + "/tdic-session"
    with httpx.Client(
        transport=transport, trust_env=False, follow_redirects=False, timeout=20
    ) as client:
        with client.stream(
            "POST" if bind else "DELETE",
            url,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/octet-stream",
            },
            content=load_session().token.get_secret_value().encode("ascii")
            if bind
            else None,
        ) as response:
            return response.status_code


def cloud_command(args: list[str]) -> int:
    """Keep credentials outside CLI arguments, MCP inputs and stdout."""
    if not sys.stdin.isatty() or len(args) != 1:
        print("Use a local terminal with no extra arguments.", file=sys.stderr)
        return 2
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Personal MCP key (not the TDIC password): ")
        if not re.fullmatch("[A-Za-z0-9_-]{32,256}", key):
            print("Invalid personal key format.", file=sys.stderr)
            return 2
        if args[0] == "cloud-key-digest":
            print(hashlib.sha256(key.encode("ascii")).hexdigest())
            return 0
        bind = args[0] == "cloud-bind"
        print(
            "Trusted EP MCP HTTPS origin (without /mcp): ",
            end="",
            file=sys.stderr,
            flush=True,
        )
        origin = input().strip()
        if bind:
            print(
                "The operator can access the current TDIC token. Type BIND to upload: ",
                end="",
                file=sys.stderr,
                flush=True,
            )
            if input() != "BIND":
                return 2
        status = exchange(origin, key, bind=bind)
        if status != 204:
            print(f"Cloud session request failed (HTTP {status}).", file=sys.stderr)
            return 1
        print(
            "Cloud session bound." if bind else "Cloud session removed.",
            file=sys.stderr,
        )
        return 0
    except (Exception, KeyboardInterrupt):
        print(
            "Cloud request failed. Check local login, trusted origin and TLS.",
            file=sys.stderr,
        )
        return 1
