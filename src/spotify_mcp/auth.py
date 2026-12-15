"""Spotify OAuth settings, loopback login and tool credentials."""

import base64
import hashlib
import os
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from pydantic import BaseModel, Field

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
CALLBACK_PATH = "/callback"
REDIRECT_URI = f"http://127.0.0.1:8888{CALLBACK_PATH}"
SCOPES = (
    "playlist-read-private playlist-read-collaborative "
    "playlist-modify-private playlist-modify-public ugc-image-upload "
    "user-library-read user-library-modify user-follow-read user-follow-modify "
    "user-top-read user-read-recently-played "
    "user-read-playback-state user-modify-playback-state"
)
LOGIN_HINT = (
    "Run `spotify-mcp login` with SPOTIFY_CLIENT_ID set, "
    "update SPOTIFY_REFRESH_TOKEN and restart the server."
)


class AuthError(Exception):
    """An authorization error safe to display to the user."""


class Tokens(BaseModel):
    client_id: str
    access_token: str = Field(min_length=1, repr=False)
    refresh_token: str = Field(min_length=1, repr=False)
    expires_at: float


def authorize(client_id: str, verifier: str) -> str:
    """Return a single state-validated authorization code from the browser."""
    state = secrets.token_urlsafe(32)
    digest = hashlib.sha256(verifier.encode()).digest()
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "scope": SCOPES,
            "redirect_uri": REDIRECT_URI,
            "state": state,
            "code_challenge_method": "S256",
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"="),
        }
    )
    url = f"{AUTHORIZE_URL}?{query}"
    redirect = urlsplit(REDIRECT_URI)
    done = threading.Event()
    code = None

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # The request line contains a one-time authorization code.
            pass

        def do_GET(self):
            nonlocal code
            target = urlsplit(self.path)
            params = parse_qs(target.query)
            if target.path != redirect.path:
                self.send_error(404)
                return
            if params.get("state") != [state] or done.is_set():
                self.send_error(400, "Invalid authorization state")
                return
            if "error" not in params:
                code = params.get("code", [None])[0]
            self.send_response(200 if code else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            done.set()
            self.wfile.write(b"Return to the terminal to check Spotify sign-in.")

    with ThreadingHTTPServer((redirect.hostname, redirect.port), Callback) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            print(f"Sign in to Spotify in your browser:\n{url}", file=sys.stderr)
            webbrowser.open(url)
            if not done.wait(timeout=180):
                raise AuthError(f"Login timed out. Check the redirect URI: {REDIRECT_URI}")
        finally:
            server.shutdown()
            thread.join()
    if not code:
        raise AuthError("Spotify authorization was denied.")
    return code


class TokenStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._tokens: Tokens | None = None

    @staticmethod
    def _exchange(http: httpx.Client, client_id: str, **form: str) -> Tokens:
        response = http.post(TOKEN_URL, data={"client_id": client_id, **form})
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise AuthError(f"Invalid Spotify token response ({response.status_code}).") from None
        if not response.is_success:
            if data.get("error") == "invalid_grant":
                raise AuthError(f"Spotify authorization expired or was revoked. {LOGIN_HINT}")
            if data.get("error") == "invalid_client":
                raise AuthError("Spotify rejected the Client ID. Check the Developer Dashboard.")
            raise AuthError(
                f"Spotify token request failed ({response.status_code}). Try again later."
            )
        try:
            return Tokens(
                client_id=client_id,
                access_token=data["access_token"],
                refresh_token=data.get("refresh_token") or form.get("refresh_token"),
                expires_at=time.time() + int(data["expires_in"]),
            )
        except (KeyError, ValueError, TypeError):
            raise AuthError("Incomplete Spotify token response.") from None

    @classmethod
    def login(cls, http: httpx.Client) -> Tokens:
        client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
        if not client_id:
            raise AuthError("Set SPOTIFY_CLIENT_ID before signing in.")
        verifier = secrets.token_urlsafe(64)
        code = authorize(client_id, verifier)
        return cls._exchange(
            http,
            client_id,
            grant_type="authorization_code",
            code=code,
            code_verifier=verifier,
            redirect_uri=REDIRECT_URI,
        )

    def access_token(self, http: httpx.Client, rejected: str | None = None) -> str:
        # Concurrent tool calls must share the latest rotated refresh token.
        with self._lock:
            tokens = self._tokens
            if tokens is None:
                client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
                refresh = os.getenv("SPOTIFY_REFRESH_TOKEN", "").strip()
                if not client_id or not refresh:
                    raise AuthError("Set both SPOTIFY_CLIENT_ID and SPOTIFY_REFRESH_TOKEN.")
            else:
                if tokens.expires_at > time.time() + 60 and tokens.access_token != rejected:
                    return tokens.access_token
                client_id, refresh = tokens.client_id, tokens.refresh_token
            self._tokens = self._exchange(
                http, client_id, grant_type="refresh_token", refresh_token=refresh
            )
            return self._tokens.access_token


class SessionTokens:
    """FastMCP handles refresh and resolves the Spotify token for each HTTP request."""

    def access_token(self, http: httpx.Client, rejected: str | None = None) -> str:
        from fastmcp.server.dependencies import get_access_token

        token = get_access_token()
        if not token or not token.token or rejected is not None:
            raise AuthError("Spotify authorization failed. Reconnect your MCP client to sign in.")
        return token.token
