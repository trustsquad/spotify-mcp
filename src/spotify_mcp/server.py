from contextlib import asynccontextmanager

import httpx
from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider

from . import catalog, library, player, playlists
from .api import Spotify
from .auth import SessionTokens, TokenStore


def create_server(
    *, transport: httpx.BaseTransport | None = None, auth: AuthProvider | None = None
) -> FastMCP:
    @asynccontextmanager
    async def lifespan(server: FastMCP):
        with httpx.Client(transport=transport, timeout=15) as http:
            tokens = SessionTokens() if auth is not None else TokenStore()
            yield {"spotify": Spotify(http, tokens)}

    server = FastMCP(
        "Spotify",
        instructions=(
            "Use search to find Spotify IDs and URIs. IDs are bare alphanumeric "
            "strings; URIs look like spotify:track:ID. Positions are zero-based. "
            "Playback controls require Spotify Premium and default to the active device."
        ),
        lifespan=lifespan,
        auth=auth,
        mask_error_details=True,
    )
    for group in (catalog, library, playlists, player):
        group.register(server)
    return server


mcp = create_server()
