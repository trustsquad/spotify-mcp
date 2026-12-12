from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from .api import Result
from .common import ADD, CHANGE, READ, Index, Limit, Market, SpotifyID, spotify

LibraryURI = Annotated[
    str,
    Field(
        pattern=r"^spotify:((track|album|episode|show|audiobook|artist|playlist):[a-zA-Z0-9]+|user:[^,\s:]+)$"
    ),
]
LibraryItems = Annotated[list[LibraryURI], Field(min_length=1, max_length=40)]


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations=READ)
    def get_profile() -> Result:
        """Get the signed-in Spotify user's profile."""
        return spotify().request("GET", "/me")

    @mcp.tool(annotations=READ)
    def get_top_items(
        item_type: Literal["artists", "tracks"],
        time_range: Literal["short_term", "medium_term", "long_term"] = "medium_term",
        limit: Limit = 20,
        offset: Index = 0,
    ) -> Result:
        """List top artists or tracks over roughly 4 weeks, 6 months or 1 year respectively."""
        return spotify().request(
            "GET",
            f"/me/top/{item_type}",
            time_range=time_range,
            limit=limit,
            offset=offset,
        )

    @mcp.tool(annotations=READ)
    def get_followed_artists(limit: Limit = 20, after: SpotifyID | None = None) -> Result:
        """List followed artists. For the next page use artists.cursors.after."""
        return spotify().request("GET", "/me/following", type="artist", limit=limit, after=after)

    @mcp.tool(annotations=READ)
    def get_saved_items(
        item_type: Literal["tracks", "albums", "episodes", "shows", "audiobooks"],
        limit: Limit = 20,
        offset: Index = 0,
        market: Market | None = None,
    ) -> Result:
        """List saved library items. Market applies only to tracks, albums and episodes."""
        if market and item_type in ("shows", "audiobooks"):
            raise ToolError(f"Saved {item_type} do not accept a market.")
        return spotify().request(
            "GET", f"/me/{item_type}", limit=limit, offset=offset, market=market
        )

    @mcp.tool(annotations=READ)
    def check_library(uris: LibraryItems) -> Result:
        """Check saved/followed status for up to 40 Spotify URIs, in input order."""
        return spotify().request("GET", "/me/library/contains", uris=",".join(uris))

    @mcp.tool(annotations=ADD)
    def save_to_library(uris: LibraryItems) -> Result:
        """Save media or playlists, or follow artists or users, by Spotify URI."""
        return spotify().request("PUT", "/me/library", uris=",".join(uris))

    @mcp.tool(annotations=CHANGE)
    def remove_from_library(uris: LibraryItems) -> Result:
        """Unsave media or playlists, or unfollow artists or users, by Spotify URI."""
        return spotify().request("DELETE", "/me/library", uris=",".join(uris))
