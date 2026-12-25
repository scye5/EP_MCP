"""Offline tests using only synthetic credentials and mock TDIC responses."""

import json
import os
import sys
from pathlib import Path

import httpx
import pytest

from ep_mcp import server
from ep_mcp.adapters import tdic_login as auth
from ep_mcp.config import ConfigurationError, parse_config

EMAIL = "test@example.invalid"
PASSWORD = "mock-api-password"
TOKEN = "mock-tdic-token"


def test_cookie_free_exchange():
    paths = []

    def respond(request):
        paths.append(request.url.path)
        assert str(request.url).startswith("https://ep.bao.ac.cn/ep/api/")
        if request.method == "POST":
            assert json.loads(request.content) == {"email": EMAIL, "password": PASSWORD}
            return httpx.Response(
                200,
                json={"token": TOKEN},
                headers={"Set-Cookie": "session=test; Path=/"},
            )
        assert request.method == "GET" and not request.content
        assert (
            request.headers["tdic-token"] == TOKEN and "cookie" not in request.headers
        )
        return httpx.Response(
            200, json={"authenticated": True, "user": {"id": 1, "email": EMAIL}}
        )

    result = auth.login(" " + EMAIL, PASSWORD, transport=httpx.MockTransport(respond))
    assert paths == ["/ep/api/get_tokenp", "/ep/api/check_auth"]
    assert result.token.get_secret_value() == TOKEN and result.expires_at is None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(302, headers={"Location": "https://example.invalid/"}),
        httpx.Response(403, text=PASSWORD),
        httpx.Response(200, text="not JSON"),
        httpx.Response(200, json={"error": PASSWORD, "token": TOKEN}),
        httpx.Response(200, json={"token": ""}),
        httpx.Response(200, json={"token": TOKEN + "\nheader"}),
        httpx.Response(200, content=b"x" * 65537),
    ],
)
def test_no_follow_or_disclosure(response):
    def respond(request):
        assert request.url.path == auth.TOKEN_PATH
        return response

    with pytest.raises(auth.InvalidLocalEPSecret) as err:
        auth.login(EMAIL, PASSWORD, transport=httpx.MockTransport(respond))
    assert PASSWORD not in str(err.value) and TOKEN not in str(err.value)


@pytest.mark.parametrize(
    "payload",
    [
        {"error": TOKEN},
        {"authenticated": False, "user": {"id": 1}},
        {"authenticated": True},
        {"authenticated": True, "user": {"id": 1, "email": "other"}},
    ],
)
def test_invalid_check_rejected(payload):
    def respond(request):
        return httpx.Response(
            200, json={"token": TOKEN} if request.method == "POST" else payload
        )

    with pytest.raises(auth.InvalidLocalEPSecret):
        auth.login(EMAIL, PASSWORD, transport=httpx.MockTransport(respond))


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_local_session(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: EMAIL)
    monkeypatch.setattr(auth.getpass, "getpass", lambda prompt: PASSWORD)
    monkeypatch.setattr(auth, "login", lambda e, p: auth._token(TOKEN))
    assert server.main(["login"]) == 0
    path = tmp_path / ".ep-mcp" / "tdic-token"
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text() == TOKEN
    seen = []

    async def serve(config, *, credential, invalid_local_secret):
        seen.append((credential, invalid_local_secret))

    monkeypatch.setattr(server, "serve_stdio", serve)
    monkeypatch.setenv("EP_TDIC_TOKEN", "unused-synthetic")
    monkeypatch.setenv("EP_TDIC_TOKEN_EXPIRES_AT", "invalid")
    args = [
        "--tdic-session",
        "--ep-mode",
        "live",
        "--ep-start-time",
        "2000-01-01T00:00:00Z",
        "--ep-end-time",
        "2000-01-02T00:00:00Z",
    ]
    assert server.main(args) == 0
    assert seen == [(auth.load_session(), False)]
    assert (
        "EP_TDIC_TOKEN" not in os.environ
        and "EP_TDIC_TOKEN_EXPIRES_AT" not in os.environ
    )
    path.chmod(0o644)
    assert server.main(args) == 0
    assert seen[-1] == (None, True)
    assert server.main(["logout"]) == 0 and not path.exists()
    out = capsys.readouterr()
    assert not out.out and all(s not in out.err for s in (EMAIL, PASSWORD, TOKEN))


def test_no_implicit_login(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert server.main(["login"]) == 2
    assert server.main(["login", "extra"]) == 2
    assert not parse_config([]).tdic_session
    with pytest.raises(ConfigurationError):
        parse_config(["--transport", "streamable-http", "--tdic-session"])
