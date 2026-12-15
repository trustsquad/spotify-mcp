import base64
import hashlib
import sys
from contextlib import asynccontextmanager
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import pytest
from fastmcp import FastMCP, settings

from spotify_mcp import cli
from spotify_mcp.auth import REDIRECT_URI, SCOPES
from spotify_mcp.http_auth import SpotifyOAuth
from spotify_mcp.server import create_server

ORIGIN = "http://127.0.0.1:8888"
CLIENT_CALLBACK = "http://localhost:4217/oauth/callback"


@asynccontextmanager
async def running_server():
    def spotify(request):
        assert str(request.url) == "https://api.spotify.com/v1/me"
        token = request.headers["authorization"].removeprefix("Bearer ")
        assert token.startswith("spotify-")
        return httpx.Response(200, json={"id": token.removeprefix("spotify-")})

    server = create_server(auth=SpotifyOAuth("app", ORIGIN), transport=httpx.MockTransport(spotify))
    app = server.http_app(path="/mcp", stateless_http=True, json_response=True)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http,
    ):
        yield http


@pytest.fixture
def spotify_oauth(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "home", tmp_path)
    monkeypatch.setenv("SPOTIFY_REFRESH_TOKEN", "must-never-use")
    challenges = {}

    async def exchange(self, url, *, data, headers):
        assert url == "https://accounts.spotify.com/api/token"
        assert data["client_id"] == "app"
        assert "Authorization" not in headers and "client_secret" not in data
        if data["grant_type"] == "authorization_code":
            assert data["redirect_uri"] == REDIRECT_URI
            user = data["code"]
            assert challenge(data["code_verifier"]) == challenges[user]
        else:
            assert data["grant_type"] == "refresh_token"
            user = data["refresh_token"].removeprefix("private-") + "-renewed"
        return httpx2.Response(
            200,
            json={
                "access_token": f"spotify-{user}",
                "refresh_token": f"private-{user}",
                "expires_in": 3600,
                "token_type": "Bearer",
                "scope": SCOPES,
            },
        )

    async def verify(self, request):
        assert str(request.url) == "https://api.spotify.com/v1/me"
        user = request.headers["Authorization"].removeprefix("Bearer spotify-")
        return httpx.Response(200, json={"account_id": user})

    monkeypatch.setattr(httpx2.AsyncClient, "post", exchange)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", verify)
    return challenges


def challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


async def sign_in(http, user, challenges):
    registered = await http.post(
        "/register",
        json={"redirect_uris": [CLIENT_CALLBACK], "token_endpoint_auth_method": "none"},
    )
    client_id = registered.raise_for_status().json()["client_id"]
    verifier = "a" * 64
    response = await http.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": CLIENT_CALLBACK,
            "state": "client-state",
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
            "resource": ORIGIN + "/mcp",
        },
    )
    target = urlsplit(response.headers["location"])
    assert (target.scheme, target.netloc, target.path) == (
        "https",
        "accounts.spotify.com",
        "/authorize",
    )
    params = parse_qs(target.query)
    assert params["client_id"] == ["app"]
    assert params["redirect_uri"] == [REDIRECT_URI]
    assert set(params["scope"][0].split()) == set(SCOPES.split())
    assert params["state"] != ["client-state"]
    assert params["code_challenge_method"] == ["S256"]
    assert "resource" not in params
    challenges[user] = params["code_challenge"][0]
    callback = {"state": params["state"][0], "code": user}
    request = http.build_request("GET", "/callback", params=callback)
    del request.headers["cookie"]
    assert (await http.send(request)).status_code == 400
    response = await http.get("/callback", params=callback)
    assert response.headers["location"].startswith(CLIENT_CALLBACK + "?")
    returned = parse_qs(urlsplit(response.headers["location"]).query)
    assert returned["state"] == ["client-state"]
    tokens = await http.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": returned["code"][0],
            "client_id": client_id,
            "redirect_uri": CLIENT_CALLBACK,
            "code_verifier": verifier,
        },
    )
    assert "spotify-" not in tokens.text and "private-" not in tokens.text
    return client_id, tokens.raise_for_status().json()


async def profile(http, bearer):
    response = await http.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {bearer}",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_profile"}},
    )
    return response.raise_for_status().json()["result"]["structuredContent"]["id"]


async def test_http_oauth_discovery_and_rejection(spotify_oauth):
    async with running_server() as http:
        response = await http.post("/mcp")
        assert response.status_code == 401
        assert "/.well-known/oauth-protected-resource/mcp" in response.headers["www-authenticate"]
        response = await http.post("/mcp", headers={"Authorization": "Bearer spotify-alice"})
        assert response.status_code == 401
        metadata = await http.get("/.well-known/oauth-authorization-server")
        assert metadata.json()["authorization_endpoint"] == ORIGIN + "/authorize"
        assert (await http.get("/callback?state=bad&code=x")).status_code == 400
        bad = await http.post("/register", json={"redirect_uris": ["https://untrusted.example/"]})
        assert bad.status_code == 400


@pytest.mark.parametrize("flags, cimd", [([], True), (["--disable-cimd"], False)])
async def test_serve_cimd_and_dynamic_registration(monkeypatch, spotify_oauth, flags, cimd):
    callback = "https://client.example.com/api/apps/callback"
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "app")
    monkeypatch.setattr(
        sys, "argv", ["spotify-mcp", "serve", "--client-redirect-uri", callback, *flags]
    )
    with patch.object(FastMCP, "run", autospec=True) as run:
        cli.main()
    server = run.call_args.args[0]
    app = server.http_app(path="/mcp", stateless_http=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
        metadata = (await http.get("/.well-known/oauth-authorization-server")).json()
        assert metadata.get("client_id_metadata_document_supported", False) is cimd
        assert metadata["registration_endpoint"] == ORIGIN + "/register"
        registered = await http.post(
            metadata["registration_endpoint"],
            json={"redirect_uris": [callback], "token_endpoint_auth_method": "none"},
        )
        assert registered.raise_for_status().json()["client_id"]


async def test_http_sessions_survive_restart_and_refresh_independently(spotify_oauth, tmp_path):
    async with running_server() as http:
        client_id, alice = await sign_in(http, "alice", spotify_oauth)
        _, bob = await sign_in(http, "bob", spotify_oauth)
        assert await profile(http, alice["access_token"]) == "alice"
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"private-alice" not in path.read_bytes()
    async with running_server() as http:
        assert await profile(http, bob["access_token"]) == "bob"
        response = await http.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": alice["refresh_token"],
            },
        )
        renewed = response.raise_for_status().json()
        assert await profile(http, renewed["access_token"]) == "alice-renewed"
        assert await profile(http, bob["access_token"]) == "bob"


def test_serve_requires_client_id(monkeypatch, capsys):
    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["spotify-mcp", "serve"])
    with pytest.raises(SystemExit, match="1"):
        cli.main()
    assert "SPOTIFY_CLIENT_ID" in capsys.readouterr().err
