# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2", "httpx>=0.27,<1", "keyring>=25,<26", "ruamel.yaml>=0.18,<0.20", "tomlkit>=0.13,<1"]
# ///
"""Authorize desktop agents against the hosted EP MCP using one browser login."""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import keyring
import tomlkit
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright
from ruamel.yaml import YAML

ORIGIN = "https://59.110.221.97:30765"
MCP_URL = ORIGIN + "/mcp"
PORTAL = ORIGIN + "/authorize"
NAME = "ep_mcp"
KEY_NAME = "MCP_EP_MCP_API_KEY"
SERVICE = "EP MCP " + ORIGIN
KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
CLIENTS = {"codex": "CODEX_HOME", "dsh": "DSH_HOME", "hermes": "HERMES_HOME"}
HEADER_HELPER = f'''# /// script
# requires-python = ">=3.11"
# dependencies = ["keyring>=25,<26"]
# ///
import json
import re
import sys
from datetime import UTC, datetime
import keyring

try:
    value = keyring.get_password({SERVICE!r}, {NAME!r})
    if sys.argv[1:] == ["--check"]:
        raise SystemExit(0)
    entry = json.loads(value or "null")
    if (not isinstance(entry, dict)
            or not re.fullmatch(r"[A-Za-z0-9_-]{{43}}", entry["key"])
            or datetime.fromisoformat(entry["expires_at"]) <= datetime.now(UTC)):
        raise ValueError()
    print(json.dumps({{"X-EP-MCP-Access-Token": entry["key"]}}))
except Exception:
    sys.exit("EP MCP authorization is missing or expired. Run the authorization tool again.")
'''


class SetupError(Exception):
    """A message safe to display without exposing credentials."""


def edit(
    path: Path, update: Callable[[str], str], *, private: bool = False, write: bool = True,
) -> None:
    """Make a scoped, atomic edit and detect concurrent changes."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SetupError(f"Unsupported settings file: {path}")
    original = path.read_bytes() if path.exists() else None
    updated = update((original or b"").decode("utf-8-sig")).encode("utf-8")
    if not write or (original == updated and not private):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ep-write-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(updated)
            stream.close()
            if private and os.name != "nt":
                temporary.chmod(0o600)
            if path.is_symlink() or (path.read_bytes() if path.exists() else None) != original:
                raise SetupError(f"Settings changed during authorization. Retry: {path}")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def yaml_edit(text: str, initial: Any, update: Callable[[Any], None]) -> str:
    yaml = YAML()
    document = yaml.load(text)
    if document is None:
        document = initial
    update(document)
    output = io.StringIO()
    yaml.dump(document, output)
    return output.getvalue()


def use_server(servers: Any) -> Any:
    if NAME not in servers:
        servers[NAME] = {}
    server = servers[NAME]
    if not hasattr(server, "get") or server.get("url", MCP_URL) != MCP_URL or "command" in server:
        raise SetupError(f"The {NAME} entry belongs to a different server.")
    server["url"] = MCP_URL
    return server


def remove_auth_headers(server: Any, field: str) -> None:
    headers = server.get(field, {})
    for name in tuple(headers):
        if name.lower() in {"authorization", "x-ep-mcp-access-token", "tdic-token"}:
            del headers[name]


def codex_setup(home: Path, *, write: bool) -> None:
    uv = shutil.which("uv")
    if uv is None:
        raise SetupError("uv must stay available for the Codex header helper.")
    helper = home / "ep-mcp-headers.py"
    if helper.exists() and helper.read_text(encoding="utf-8") != HEADER_HELPER:
        raise SetupError(f"An existing header helper needs review: {helper}")
    words = [uv, "run", "--offline", "--script", str(helper)]
    if not write:
        try:
            keyring.get_password(SERVICE, NAME)
        except Exception:
            raise SetupError("Codex needs an accessible system keyring.") from None
    else:
        if not helper.exists():
            edit(helper, lambda text: HEADER_HELPER)
        if subprocess.run([uv, "run", "--script", str(helper), "--check"], timeout=120).returncode:
            raise SetupError("Codex could not prepare the local header helper.")
    if os.name == "nt":
        script = "& " + " ".join("'" + word.replace("'", "''") + "'" for word in words)
        script += "\nexit $LASTEXITCODE"
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        command = f"powershell.exe -NoProfile -NonInteractive -EncodedCommand {encoded}"
    else:
        command = shlex.join(words)

    def update(text: str) -> str:
        document = tomlkit.parse(text)
        if "mcp_servers" not in document:
            document["mcp_servers"] = tomlkit.table()
        servers = document["mcp_servers"]
        server = use_server(servers)
        if server.get("environment_id", "local") != "local" or server.get("experimental_environment") == "remote":
            raise SetupError("Codex must connect to EP MCP from its local environment.")
        for name in ("bearer_token_env_var", "oauth", "auth"):
            server.pop(name, None)
        remove_auth_headers(server, "http_headers")
        remove_auth_headers(server, "env_http_headers")
        server["http_headers_helper"] = command
        server["enabled"] = True
        return tomlkit.dumps(document)

    edit(home / "config.toml", update, write=write)


def dsh_rows(document: Any) -> list[Any]:
    if not isinstance(document, list):
        raise SetupError("Expected a DeepSeek Harness Cordis patch list.")
    return [
        row
        for operation in document if isinstance(operation, dict)
        for row in (operation.get("insert") or []) if isinstance(row, dict)
        if row.get("id") == "mcp-ep-mcp"
        or (isinstance(row.get("config"), dict) and row["config"].get("serverName") == NAME)
    ]


def dsh_setup(home: Path, profile: str | None, *, write: bool) -> None:
    """Keep an existing direct EP MCP insert in its original profile."""
    global_patch = home / "cordis.patch.yml"
    if profile:
        paths = [home / "profiles" / profile / "cordis.patch.yml"]
    else:
        candidates = [global_patch, *sorted((home / "profiles").glob("*/cordis.patch.yml"))]
        existing = []
        for path in candidates:
            if path.is_file() and dsh_rows(YAML().load(path.read_text(encoding="utf-8-sig")) or []):
                existing.append(path)
        if global_patch in existing and len(existing) > 1:
            raise SetupError("EP MCP is present in both home and profile patches. Select --dsh-profile.")
        paths = existing or [global_patch]

    def update(document: Any) -> None:
        matches = dsh_rows(document)
        config = {
            "serverName": NAME,
            "transport": "streamable-http",
            "url": MCP_URL,
            "expandTemplates": True,
        }
        if len(matches) > 1:
            raise SetupError("DeepSeek Harness has multiple EP MCP rows in this layer.")
        if matches:
            row = matches[0]
            if (row.get("name") != "@deepseek-ai/dsh-mcp-client"
                    or not isinstance(row.get("config"), dict)
                    or row["config"].get("url") != MCP_URL):
                raise SetupError("The DeepSeek Harness EP MCP row belongs to another server.")
            row["config"].update(config)
            row["config"].pop("oauth", None)
            remove_auth_headers(row["config"], "headers")
        else:
            row = {"id": "mcp-ep-mcp", "name": "@deepseek-ai/dsh-mcp-client", "config": config}
            document.append({"insert": [row]})
        row["config"].setdefault("headers", {})["Authorization"] = f"Bearer ${{credential:{KEY_NAME}}}"
        inject = row.setdefault("inject", [])
        if isinstance(inject, list) and "credentials" not in inject:
            inject.append("credentials")
        row["disabled"] = False

    for path in paths:
        edit(path, lambda text: yaml_edit(text, [], update), write=write)


def hermes_setup(home: Path, *, write: bool) -> None:
    def update(document: Any) -> None:
        if not isinstance(document, dict):
            raise SetupError("Expected a Hermes settings mapping.")
        server = use_server(document.setdefault("mcp_servers", {}))
        server.pop("auth", None)
        remove_auth_headers(server, "headers")
        server.setdefault("headers", {})["Authorization"] = f"Bearer ${{{KEY_NAME}}}"
        server["enabled"] = True

    edit(home / "config.yaml", lambda text: yaml_edit(text, {}, update), write=write)


def write_secret(client: str, home: Path, token: str, expiry: datetime) -> None:
    if client == "codex":
        keyring.set_password(SERVICE, NAME, json.dumps({"key": token, "expires_at": expiry.isoformat()}))
    elif client == "dsh":
        def update(document: Any) -> None:
            if not isinstance(document, dict) or document.setdefault("version", 1) != 1:
                raise SetupError("Unsupported DeepSeek Harness credentials format.")
            document.setdefault("refs", {})[KEY_NAME] = token

        edit(home / ".credentials.yaml", lambda text: yaml_edit(text, {}, update), private=True)
    else:
        pattern = re.compile(rf"^\s*(?:export\s+)?{KEY_NAME}\s*=")

        def update(text: str) -> str:
            lines = [line for line in text.splitlines() if not pattern.match(line)]
            return "\n".join([*lines, f"{KEY_NAME}={token}", ""])

        edit(home / ".env", update, private=True)


def browser_key(renew: bool, channel: str | None) -> str:
    """Observe the issued key from a new browser context on the exact HTTPS page."""
    with sync_playwright() as browser_tools:
        channels = [channel] if channel else ["msedge", "chrome", "chromium"]
        browser = None
        for candidate in channels:
            try:
                browser = browser_tools.chromium.launch(channel=candidate, headless=False)
                break
            except BrowserError:
                continue
        if browser is None:
            raise SetupError("A local Edge or Chrome browser could not be launched.")
        try:
            page = browser.new_context().new_page()
            page.goto(PORTAL, timeout=20_000)
            if page.url != PORTAL:
                raise SetupError("The authorization page changed its URL.")
            if renew:
                page.locator("#replace").check(timeout=5_000)
            field = page.wait_for_function(
                """expected => {
                    if (location.href !== expected || document.querySelector('#result')?.hidden !== false)
                        return false;
                    const value = document.querySelector('#key')?.value;
                    return value && /^[A-Za-z0-9_-]{43}$/.test(value) ? value : false;
                }""",
                arg=PORTAL,
                timeout=300_000,
            )
            token = field.json_value()
        finally:
            browser.close()
    if not isinstance(token, str) or not KEY_PATTERN.fullmatch(token):
        raise SetupError("The portal did not return a personal MCP key.")
    return token


def verify_binding(token: str) -> tuple[datetime, list[str]]:
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=15) as client:
        response = client.get(ORIGIN + "/tdic-session", headers={"Authorization": f"Bearer {token}"})
    if response.status_code != 200:
        raise SetupError(f"EP MCP did not accept the issued binding (HTTP {response.status_code}).")
    info = response.json()
    expiry = datetime.fromisoformat(info["expires_at"])
    permissions = [role for role in ("WXT_ACCESS", "TA_TOOLS", "FXT_ACCESS", "FXT_VIEW")
                   if role in info["permissions_at_binding"]]
    if info["status"] != "bound" or expiry <= datetime.now(UTC) or not permissions:
        raise SetupError("The issued binding has expired or has no usable TDIC permissions.")
    return expiry, permissions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", nargs="+", choices=tuple(CLIENTS), help="Defaults to detected clients")
    parser.add_argument("--renew", action="store_true", help="Replace this TDIC account's prior binding")
    parser.add_argument("--browser", choices=("msedge", "chrome", "chromium"))
    parser.add_argument("--dsh-profile", help="Write to this DSH profile instead of the home patch")
    args = parser.parse_args()
    if args.dsh_profile and not re.fullmatch(r"[A-Za-z0-9_-]+", args.dsh_profile):
        parser.error("invalid DSH profile name")
    homes = {name: Path(os.environ.get(var) or Path.home() / f".{name}").expanduser().absolute()
             for name, var in CLIENTS.items()}
    clients = list(dict.fromkeys(args.clients or [
        name for name, home in homes.items() if home.is_dir() or shutil.which(name)
    ]))
    if not clients:
        parser.error("No clients detected. Select installed clients with --clients.")
    setups = {
        "codex": codex_setup,
        "dsh": lambda home, *, write: dsh_setup(home, args.dsh_profile, write=write),
        "hermes": hermes_setup,
    }
    try:
        for name in clients:
            setups[name](homes[name], write=False)
        print("Complete TDIC authorization in the browser. Selected clients: " + ", ".join(clients), flush=True)
        token = browser_key(args.renew, args.browser)
        expiry, permissions = verify_binding(token)
    except SetupError as exc:
        print(exc, file=sys.stderr)  
        return 1
    except (Exception, KeyboardInterrupt):
        print("Authorization or configuration failed. Check the client files and browser, then retry.", file=sys.stderr)
        return 1
    failed = False
    for name in clients:
        try:
            setups[name](homes[name], write=True)
            write_secret(name, homes[name], token, expiry)
        except Exception:
            failed = True
            print(f"{name}: credential update failed.", file=sys.stderr)
        else:
            print(f"{name}: authorized through {expiry.astimezone().isoformat(timespec='seconds')}")
    print("Verified TDIC permissions: " + ", ".join(permissions))
    print("Reconnect any client that still holds its previous MCP session.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
