import base64
import hashlib
import sys
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from spotify_mcp import auth, cli
from spotify_mcp.api import Spotify
from spotify_mcp.auth import AuthError, TokenStore


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "client")
    monkeypatch.setenv("SPOTIFY_REFRESH_TOKEN", "initial")
    return TokenStore()


def test_login_validates_state_and_exchanges_pkce(store, monkeypatch, unused_tcp_port):
    redirect = f"http://127.0.0.1:{unused_tcp_port}/callback"
    monkeypatch.setattr(auth, "REDIRECT_URI", redirect)
    authorization = {}

    def browser(url):
        authorization.update(parse_qs(urlsplit(url).query))
        assert authorization["redirect_uri"] == [redirect]
        assert authorization["code_challenge_method"] == ["S256"]
        with httpx.Client(trust_env=False) as local:
            assert local.get(redirect + "?state=wrong&code=x").status_code == 400
            response = local.get(
                redirect, params={"state": authorization["state"][0], "code": "ok"}
            )
            assert response.status_code == 200

    def exchange(request):
        assert str(request.url) == "https://accounts.spotify.com/api/token"
        form = parse_qs(request.content.decode())
        assert form["code"] == ["ok"]
        assert form["client_id"] == ["client"]
        assert "client_secret" not in form
        digest = hashlib.sha256(form["code_verifier"][0].encode()).digest()
        assert (
            base64.urlsafe_b64encode(digest).decode().rstrip("=")
            == authorization["code_challenge"][0]
        )
        return httpx.Response(
            200,
            json={
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_in": 3600,
            },
        )

    monkeypatch.setattr(auth.webbrowser, "open", browser)
    with httpx.Client(transport=httpx.MockTransport(exchange)) as http:
        tokens = store.login(http)
        assert tokens.client_id == "client"
        assert tokens.refresh_token == "refresh"


@pytest.mark.parametrize("rotated", [True, False])
def test_unauthorized_refreshes_once_and_preserves_rotation(store, rotated):
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.host == "accounts.spotify.com":
            assert "authorization" not in request.headers
            expected = "rotated" if rotated and len(calls) > 1 else "initial"
            assert parse_qs(request.content.decode()) == {
                "client_id": ["client"],
                "grant_type": ["refresh_token"],
                "refresh_token": [expected],
            }
            data = {"access_token": "old" if len(calls) == 1 else "new", "expires_in": 3600}
            if rotated:
                data["refresh_token"] = "rotated"
            return httpx.Response(200, json=data)
        if request.headers["authorization"] == "Bearer old":
            return httpx.Response(401)
        assert request.headers["authorization"] == "Bearer new"
        return httpx.Response(200, json={"id": "listener"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        assert Spotify(http, store).request("GET", "/me") == {"id": "listener"}
        assert store.access_token(http, rejected="old") == "new"
    assert calls == ["/api/token", "/v1/me", "/api/token", "/v1/me"]


@pytest.mark.parametrize("missing", ["SPOTIFY_CLIENT_ID", "SPOTIFY_REFRESH_TOKEN"])
def test_credentials_required_even_with_static_token(store, monkeypatch, missing):
    monkeypatch.setenv("SPOTIFY_ACCESS_TOKEN", "ignored")
    monkeypatch.delenv(missing)
    transport = httpx.MockTransport(lambda req: pytest.fail("Unexpected token request"))
    with httpx.Client(transport=transport) as http, pytest.raises(AuthError, match=missing):
        store.access_token(http)


def test_login_prints_environment_credentials(monkeypatch, capsys):
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "client")
    monkeypatch.delenv("SPOTIFY_REFRESH_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["spotify-mcp", "login"])
    monkeypatch.setattr(auth, "authorize", lambda client_id, verifier: "code")
    monkeypatch.setattr(
        httpx.Client,
        "post",
        lambda *args, **kwargs: httpx.Response(
            200, json={"access_token": "private", "refresh_token": "initial", "expires_in": 3600}
        ),
    )
    cli.main()
    assert capsys.readouterr().out == "SPOTIFY_CLIENT_ID=client\nSPOTIFY_REFRESH_TOKEN=initial\n"


def test_refreshes_before_expiry_using_rotated_token(store):
    calls = []

    def exchange(request):
        form = parse_qs(request.content.decode())
        assert form["client_id"] == ["client"]
        assert form["grant_type"] == ["refresh_token"]
        calls.append(form["refresh_token"][0])
        return httpx.Response(
            200,
            json={
                "access_token": f"token{len(calls)}",
                "expires_in": 30 if len(calls) == 1 else 3600,
                "refresh_token": "rotated",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(exchange)) as http:
        assert store.access_token(http) == "token1"
        assert store.access_token(http) == "token2"
        assert store.access_token(http, rejected="token1") == "token2"
    assert calls == ["initial", "rotated"]


def test_invalid_grant_explains_how_to_reauthorize(store):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(400, json={"error": "invalid_grant"})
    )
    with (
        httpx.Client(transport=transport) as http,
        pytest.raises(AuthError, match="login.*SPOTIFY_REFRESH_TOKEN"),
    ):
        store.access_token(http)
