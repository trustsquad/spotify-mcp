"""Spotify PKCE behind FastMCP's Streamable HTTP OAuth endpoints."""

import hashlib
import os
import secrets
from urllib.parse import parse_qs, urlsplit

import httpx
from fastmcp import settings
from fastmcp.server.auth import AccessToken, OAuthProxy, TokenVerificationError, TokenVerifier
from fastmcp.utilities.token_cache import TokenCache
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route

from .auth import AUTHORIZE_URL, CALLBACK_PATH, SCOPES, TOKEN_URL, AuthError


def _signing_key(client_id: str, base_url: str) -> bytes:
    # FastMCP keys its encrypted on-disk OAuth store by the signing key. PKCE
    # uses no client secret, so persist a random key per app and issuer.
    directory = settings.home / "spotify-mcp"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = hashlib.sha256(f"{client_id}\0{base_url}".encode()).hexdigest()
    path = directory / f"{name}.key"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        key = path.read_bytes()
        if len(key) != 64:
            raise AuthError(f"Invalid OAuth signing key: {path}")
        return key
    with os.fdopen(fd, "wb") as file:
        key = secrets.token_hex(32).encode()
        file.write(key)
        return key


class SpotifyVerifier(TokenVerifier):
    """Verify opaque Spotify tokens without spending API quota on every MCP message."""

    def __init__(self):
        super().__init__()
        self.cache = TokenCache(ttl_seconds=60)

    async def verify_token(self, token: str) -> AccessToken | None:
        hit, cached = self.cache.get(token)
        if hit:
            return cached
        try:
            async with httpx.AsyncClient(timeout=15) as http:
                response = await http.get(
                    "https://api.spotify.com/v1/me", headers={"Authorization": f"Bearer {token}"}
                )
            if response.status_code in (401, 403):
                return None
            response.raise_for_status()
            profile = response.json()
            if not isinstance(profile, dict):
                raise TypeError
            user_id = profile.get("account_id") or profile.get("id")
            if not isinstance(user_id, str) or not user_id:
                raise ValueError
        except (httpx.HTTPError, TypeError, ValueError):
            raise TokenVerificationError("Could not verify the Spotify account.") from None
        result = AccessToken(token=token, client_id=user_id, subject=user_id, scopes=[])
        self.cache.set(token, result)
        return result


class SpotifyOAuth(OAuthProxy):
    def __init__(
        self,
        client_id: str,
        base_url: str,
        client_redirect_uris: list[str] | None = None,
        *,
        enable_cimd: bool = True,
    ):
        super().__init__(
            base_url=base_url,
            enable_cimd=enable_cimd,
            redirect_path=CALLBACK_PATH,
            upstream_authorization_endpoint=AUTHORIZE_URL,
            upstream_token_endpoint=TOKEN_URL,
            upstream_client_id=client_id,
            jwt_signing_key=_signing_key(client_id, base_url),
            token_verifier=SpotifyVerifier(),
            token_expiry_threshold_seconds=60,
            valid_scopes=SCOPES.split(),
            forward_resource=False,
            # Go straight to Spotify. Only send codes back to local listeners
            # or explicitly trusted clients, and always prompt at Spotify.
            require_authorization_consent="external",
            extra_authorize_params={"show_dialog": "true"},
            allowed_client_redirect_uris=[
                "http://127.0.0.1:*",
                "http://localhost:*",
                "http://[::1]:*",
                *(client_redirect_uris or []),
            ],
        )
        self.required_scopes = SCOPES.split()

    def get_routes(self, mcp_path: str | None = None) -> list[Route]:
        routes = super().get_routes(mcp_path)
        # A direct redirect skips FastMCP's consent page, which normally
        # binds the callback to the browser. Sign the state on /authorize instead.
        route = next(route for route in routes if route.path == "/authorize")

        async def start(request: Request) -> Response:
            response = await route.endpoint(request)
            location = response.headers.get("location", "")
            if location.startswith(AUTHORIZE_URL + "?"):
                state = parse_qs(urlsplit(location).query)["state"][0]
                self._set_consent_binding_cookie(response, state, state)
            return response

        routes[routes.index(route)] = Route(route.path, start, methods=route.methods)
        return routes

    async def _handle_idp_callback(self, request: Request) -> Response:
        state = request.query_params.get("state")
        if not state or not self._verify_consent_binding_cookie(request, state, state):
            return PlainTextResponse("Invalid Spotify sign-in session.", status_code=400)
        return await super()._handle_idp_callback(request)

    def _uses_alternate_verification(self) -> bool:
        # /me verifies identity; take the granted scopes from the token response.
        return True

    def _prepare_scopes_for_upstream_refresh(self, scopes: list[str]) -> list[str]:
        # Spotify's PKCE refresh only takes client_id, grant_type and refresh_token.
        return []
