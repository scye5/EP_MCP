"""Explicit local TDIC login for stdio. Never prompt on an MCP connection."""

import getpass
import json
import os
import stat
import sys
import tempfile
import warnings
from pathlib import Path

import httpx
from pydantic import SecretStr

from ep_mcp.adapters.ep_auth import EPCredential, InvalidLocalEPSecret
from ep_mcp.adapters.live_ep import AUTH_PATH, ORIGIN

TOKEN_PATH = "/ep/api/get_tokenp"
VAULT_ENTRY = ("ep-mcp/ep.bao.ac.cn", "stdio")


def _token(value: object) -> EPCredential:
    if not isinstance(value, str) or not value.strip():
        raise InvalidLocalEPSecret("Missing TDIC token.")
    token = value.strip()
    if not token.isascii() or not token.isprintable():
        raise InvalidLocalEPSecret("Invalid TDIC token.")
    return EPCredential(SecretStr(token))


def login(
    email: str, password: str, *, transport: httpx.BaseTransport | None = None
) -> EPCredential:
    """Validate the issued token separately from any login cookies."""
    if not email.strip() or not password:
        raise InvalidLocalEPSecret("Enter the TDIC email and API password.")

    def request(path: str, token: str | None = None) -> dict[str, object]:
        stage = "login" if token is None else "token verification"
        # A fresh client for each step prevents cookie-based authentication.
        try:
            with (
                httpx.Client(
                    timeout=10,
                    trust_env=False,
                    follow_redirects=False,
                    transport=transport,
                    headers={"Accept-Encoding": "identity"},
                ) as client,
                client.stream(
                    "POST" if token is None else "GET",
                    ORIGIN + path,
                    json={"email": email.strip(), "password": password}
                    if token is None
                    else None,
                    headers={"tdic-token": token} if token is not None else {},
                ) as response,
            ):
                if response.status_code != 200:
                    raise InvalidLocalEPSecret(
                        f"TDIC {stage} failed (HTTP {response.status_code})."
                    )
                data = bytearray()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > 65536:
                        raise InvalidLocalEPSecret("Oversized TDIC response.")
                    data.extend(chunk)
                payload = json.loads(data)
        except InvalidLocalEPSecret:
            raise
        except (httpx.HTTPError, ValueError, RecursionError):
            raise InvalidLocalEPSecret(
                f"TDIC {stage} failed. Check HTTPS and response format."
            ) from None
        if not isinstance(payload, dict) or payload.get("error"):
            raise InvalidLocalEPSecret(f"TDIC {stage} rejected.")
        return payload

    credential = _token(request(TOKEN_PATH).get("token"))
    auth = request(AUTH_PATH, credential.token.get_secret_value())
    user = auth.get("user")
    if (
        auth.get("authenticated") is not True
        or not isinstance(user, dict)
        or type(user.get("id")) is not int
    ):
        raise InvalidLocalEPSecret("TDIC did not verify the account.")
    if "email" in user and str(user["email"]).casefold() != email.strip().casefold():
        raise InvalidLocalEPSecret("TDIC returned a different account.")
    return credential


def _session_path() -> Path:
    root = Path.home() / ".ep-mcp"
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise InvalidLocalEPSecret("Expected a private ~/.ep-mcp directory (0700).")
    return root / "tdic-token"


def _store(credential: EPCredential | None) -> None:
    """Replace only a verified token, or remove the local copy on logout."""
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        vault = WinVaultKeyring()
        if credential:
            vault.set_password(*VAULT_ENTRY, credential.token.get_secret_value())
        elif vault.get_password(*VAULT_ENTRY) is not None:
            vault.delete_password(*VAULT_ENTRY)
        return
    path = _session_path()
    if credential is None:
        path.unlink(missing_ok=True)
        return
    file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with file:
            file.write(credential.token.get_secret_value().encode("ascii"))
        os.replace(file.name, path)
    finally:
        Path(file.name).unlink(missing_ok=True)


def load_session() -> EPCredential:
    """Fail closed when an explicitly selected local session is unavailable."""
    try:
        if sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring

            return _token(WinVaultKeyring().get_password(*VAULT_ENTRY))
        path = _session_path()
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise InvalidLocalEPSecret("Unsafe TDIC token file.")
        with path.open("rb") as file:
            return _token(file.read(8193).decode("ascii"))
    except Exception:
        raise InvalidLocalEPSecret(
            "Local TDIC session unavailable. Run ep-mcp login."
        ) from None


def account_command(args: list[str]) -> int:
    """Run outside MCP. Never accept a password via arguments or pipes."""
    if len(args) != 1 or (args[0] == "login" and not sys.stdin.isatty()):
        print("Run ep-mcp login or ep-mcp logout in a local terminal.", file=sys.stderr)
        return 2
    try:
        if args[0] == "logout":
            _store(None)
            print("Local token removed. Stop existing stdio sessions.", file=sys.stderr)
        else:
            print("TDIC email: ", end="", file=sys.stderr, flush=True)
            email = input()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                credential = login(email, getpass.getpass("TDIC API password: "))
            _store(credential)
            print(
                "TDIC login verified. Reconnect stdio with --tdic-session.",
                file=sys.stderr,
            )
        return 0
    except InvalidLocalEPSecret as exc:
        print(str(exc), file=sys.stderr)
    except (Exception, KeyboardInterrupt):
        print("TDIC session update failed or cancelled.", file=sys.stderr)
    return 1
