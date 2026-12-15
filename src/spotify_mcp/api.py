"""HTTP transport shared by the FastMCP tools."""

import math
import re
import time
from typing import Any

import httpx
from fastmcp.exceptions import ToolError

from .auth import LOGIN_HINT, AuthError, SessionTokens, TokenStore

Result = dict[str, Any]


def _error(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            return error
    return {}


def _failure(response: httpx.Response, path: str) -> ToolError:
    status = response.status_code
    message = _error(response).get("message") or response.reason_phrase
    if status == 401:
        message = f"Authorization failed. {LOGIN_HINT}"
    elif status == 403:
        message = (
            f"{message}. Check the app's user allowlist, app owner's Premium "
            "subscription and granted scopes. Playback control also requires Premium."
        )
    elif status == 404:
        if path.startswith("/me/player"):
            message = f"{message}. Open Spotify on a device and check get_devices."
        elif path.startswith("/playlists/"):
            message = f"{message}. Check playlist access; editorial items may be unavailable."
    elif status >= 500:
        message = "Spotify is temporarily unavailable. Try again later."
    return ToolError(f"Spotify {status}: {message}")


class Spotify:
    def __init__(self, http: httpx.Client, tokens: TokenStore | SessionTokens):
        self.http = http
        self.tokens = tokens
        self.blocked_until: dict[str, float] = {}

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict | None = None,
        jpeg: str | None = None,
        **query: str | int | bool | None,
    ) -> Result:
        """Omit unspecified parameters, preserving explicit false, zero and empty lists."""
        params = {k: v for k, v in query.items() if v is not None}
        payload = {k: v for k, v in (body or {}).items() if v is not None}
        try:
            response = self._send(method, path, params, payload, jpeg)
        except AuthError as exc:
            raise ToolError(str(exc)) from None
        except httpx.HTTPError:
            raise ToolError(
                "Could not reach Spotify. Check the connection and try again."
            ) from None
        if not response.is_success:
            raise _failure(response, path)
        # Player commands have no result schema. Spotify can return a plain-text
        # acknowledgement with HTTP 200 instead of the documented empty 204.
        if method != "GET" and path.startswith("/me/player"):
            return {"success": True}
        if not response.content:
            if method == "GET":
                return {"is_playing": False, "item": None}
            return {"success": True}
        try:
            data = response.json()
        except ValueError:
            raise ToolError("Spotify returned invalid JSON.") from None
        # MCP structured content must be an object, including for array endpoints.
        return data if isinstance(data, dict) else {"items": data}

    def _send(
        self,
        method: str,
        path: str,
        params: dict,
        payload: dict,
        jpeg: str | None,
    ) -> httpx.Response:
        # Normalize object IDs so a quota block also applies to other IDs.
        endpoint = re.sub(r"^/(?!me/)([^/]+)/[^/]+", r"/\1/{id}", path)
        remaining = self.blocked_until.get(endpoint, 0) - time.monotonic()
        if remaining > 0:
            raise ToolError(f"Spotify quota exceeded. Retry in {math.ceil(remaining)} seconds.")

        token = self.tokens.access_token(self.http)
        refreshed = False
        retries = 0
        while True:
            headers = {"Authorization": f"Bearer {token}"}
            if jpeg is not None:
                headers["Content-Type"] = "image/jpeg"
            response = self.http.request(
                method,
                f"https://api.spotify.com/v1{path}",
                headers=headers,
                params=params,
                json=payload or None,
                content=jpeg,
            )
            if response.status_code == 401 and not refreshed:
                token = self.tokens.access_token(self.http, rejected=token)
                refreshed = True
                continue
            if response.status_code != 429:
                return response
            try:
                delay = max(0, int(response.headers.get("Retry-After", "1")))
            except ValueError:
                delay = 1
            if _error(response).get("reason") == "QUOTA_EXCEEDED":
                self.blocked_until[endpoint] = time.monotonic() + delay
                raise ToolError(f"Spotify quota exceeded. Retry in {delay} seconds.")
            if retries >= 2 or delay > 10:
                raise ToolError(f"Spotify rate limited this request. Retry in {delay} seconds.")
            time.sleep(delay)
            retries += 1
