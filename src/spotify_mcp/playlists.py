import base64
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from .api import Result
from .common import ADD, CHANGE, READ, Index, Limit, Market, NonEmpty, Playable, SpotifyID, spotify

PlaylistItems = Annotated[list[Playable], Field(min_length=1, max_length=100)]


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations=READ)
    def list_playlists(
        limit: Limit = 20,
        offset: Annotated[int, Field(ge=0, le=100000)] = 0,
    ) -> Result:
        """List playlists owned or followed by the signed-in user."""
        return spotify().request("GET", "/me/playlists", limit=limit, offset=offset)

    @mcp.tool(annotations=READ)
    def get_playlist(
        playlist_id: SpotifyID,
        fields: NonEmpty
        | None = "id,name,uri,external_urls,owner,description,public,collaborative,snapshot_id,items.total",
        market: Market | None = None,
    ) -> Result:
        """Get playlist metadata. Pass a Spotify fields filter or null to include all fields."""
        return spotify().request(
            "GET",
            f"/playlists/{playlist_id}",
            fields=fields,
            market=market,
            additional_types="track,episode",
        )

    @mcp.tool(annotations=READ)
    def get_playlist_items(
        playlist_id: SpotifyID,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        offset: Index = 0,
        fields: NonEmpty | None = None,
        market: Market | None = None,
    ) -> Result:
        """Page through a playlist's tracks and episodes. Optionally select Spotify fields."""
        return spotify().request(
            "GET",
            f"/playlists/{playlist_id}/items",
            limit=limit,
            offset=offset,
            fields=fields,
            market=market,
            additional_types="track,episode",
        )

    @mcp.tool(annotations=ADD)
    def create_playlist(
        name: NonEmpty,
        description: str = "",
        public: bool = False,
        collaborative: bool = False,
    ) -> Result:
        """Create an empty playlist (private by default). Then use add_playlist_items."""
        if public and collaborative:
            raise ToolError("A collaborative playlist must be private.")
        return spotify().request(
            "POST",
            "/me/playlists",
            body={
                "name": name,
                "description": description,
                "public": public,
                "collaborative": collaborative,
            },
        )

    @mcp.tool(annotations=CHANGE)
    def update_playlist(
        playlist_id: SpotifyID,
        name: NonEmpty | None = None,
        description: str | None = None,
        public: bool | None = None,
        collaborative: bool | None = None,
    ) -> Result:
        """Change only the specified playlist details. Collaborative playlists must be private."""
        if public and collaborative:
            raise ToolError("A collaborative playlist must be private.")
        if all(value is None for value in (name, description, public, collaborative)):
            raise ToolError("Specify at least one playlist detail to change.")
        return spotify().request(
            "PUT",
            f"/playlists/{playlist_id}",
            body={
                "name": name,
                "description": description,
                "public": public,
                "collaborative": collaborative,
            },
        )

    @mcp.tool(annotations=ADD)
    def add_playlist_items(
        playlist_id: SpotifyID,
        uris: PlaylistItems,
        position: Index | None = None,
    ) -> Result:
        """Append up to 100 tracks/episodes in order, or insert at a zero-based position."""
        return spotify().request(
            "POST",
            f"/playlists/{playlist_id}/items",
            body={"uris": uris, "position": position},
        )

    @mcp.tool(annotations=CHANGE)
    def remove_playlist_items(
        playlist_id: SpotifyID,
        uris: PlaylistItems,
        snapshot_id: NonEmpty | None = None,
    ) -> Result:
        """Remove tracks or episodes by URI, optionally against a playlist snapshot."""
        return spotify().request(
            "DELETE",
            f"/playlists/{playlist_id}/items",
            body={"items": [{"uri": uri} for uri in uris], "snapshot_id": snapshot_id},
        )

    @mcp.tool(annotations=CHANGE)
    def replace_playlist_items(
        playlist_id: SpotifyID,
        uris: Annotated[list[Playable], Field(max_length=100)],
    ) -> Result:
        """Overwrite the entire playlist with up to 100 items. An empty list clears it."""
        return spotify().request("PUT", f"/playlists/{playlist_id}/items", body={"uris": uris})

    @mcp.tool(annotations=CHANGE)
    def reorder_playlist_items(
        playlist_id: SpotifyID,
        range_start: Index,
        insert_before: Index,
        range_length: Annotated[int, Field(ge=1)] = 1,
        snapshot_id: NonEmpty | None = None,
    ) -> Result:
        """Move a block using original zero-based indices. Insert before playlist length to append."""
        return spotify().request(
            "PUT",
            f"/playlists/{playlist_id}/items",
            body={
                "range_start": range_start,
                "insert_before": insert_before,
                "range_length": range_length,
                "snapshot_id": snapshot_id,
            },
        )

    @mcp.tool(annotations=READ)
    def get_playlist_cover(playlist_id: SpotifyID) -> Result:
        """Get the playlist's cover image URLs and dimensions."""
        return spotify().request("GET", f"/playlists/{playlist_id}/images")

    @mcp.tool(annotations=CHANGE)
    def upload_playlist_cover(
        playlist_id: SpotifyID,
        jpeg_base64: Annotated[str, Field(max_length=256 * 1024)],
    ) -> Result:
        """Replace playlist artwork with a base64-encoded JPEG (max 256 KiB encoded, no prefix)."""
        try:
            image = base64.b64decode(jpeg_base64, validate=True)
        except ValueError:
            raise ToolError("Invalid base64 encoding.") from None
        if not image.startswith(b"\xff\xd8\xff"):
            raise ToolError("The cover must be a JPEG.")
        return spotify().request("PUT", f"/playlists/{playlist_id}/images", jpeg=jpeg_base64)
