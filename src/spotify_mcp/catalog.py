from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from .api import Result
from .common import READ, Index, Limit, Market, SpotifyID, spotify

SearchType = Literal["album", "artist", "playlist", "track", "show", "episode", "audiobook"]
CatalogType = Literal["album", "artist", "track", "show", "episode", "audiobook", "chapter"]
AlbumGroup = Literal["album", "single", "appears_on", "compilation"]
SmallLimit = Annotated[int, Field(ge=1, le=10)]


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations=READ)
    def search(
        query: Annotated[str, Field(pattern=r"\S", max_length=250)],
        types: Annotated[tuple[SearchType, ...], Field(min_length=1)] = ("track",),
        limit: SmallLimit = 5,
        offset: Annotated[int, Field(ge=0, le=1000)] = 0,
        market: Market | None = None,
        best_match: bool = False,
    ) -> Result:
        """Search Spotify by keywords or filters like artist:Miles year:1959. Limit is per type."""
        if offset + limit > 1000:
            raise ToolError("Search offset plus limit cannot exceed 1000.")
        return spotify().request(
            "GET",
            "/search",
            q=query,
            type=",".join(types),
            limit=limit,
            offset=offset,
            market=market,
            best_match=best_match,
        )

    @mcp.tool(annotations=READ)
    def get_catalog_items(
        item_type: CatalogType,
        ids: Annotated[list[SpotifyID], Field(min_length=1, max_length=50)],
        market: Market | None = None,
    ) -> Result:
        """Get metadata for up to 50 IDs of one type (20 for albums). Preserves input order."""
        if item_type == "album" and len(ids) > 20:
            raise ToolError("Request at most 20 albums at once.")
        if item_type == "artist" and market:
            raise ToolError("Artist lookup does not accept a market.")
        path = f"/{item_type}s"
        if len(ids) == 1:
            item = spotify().request("GET", f"{path}/{ids[0]}", market=market)
            return {"items": [item]}
        result = spotify().request("GET", path, ids=",".join(ids), market=market)
        return {"items": result[f"{item_type}s"]}

    @mcp.tool(annotations=READ)
    def get_artist_albums(
        artist_id: SpotifyID,
        include_groups: Annotated[list[AlbumGroup], Field(min_length=1)] | None = None,
        limit: SmallLimit = 5,
        offset: Index = 0,
        market: Market | None = None,
    ) -> Result:
        """List an artist's releases, optionally filtering album groups."""
        return spotify().request(
            "GET",
            f"/artists/{artist_id}/albums",
            include_groups=",".join(include_groups) if include_groups else None,
            limit=limit,
            offset=offset,
            market=market,
        )

    @mcp.tool(annotations=READ)
    def get_collection_items(
        collection_type: Literal["album", "show", "audiobook"],
        collection_id: SpotifyID,
        limit: Limit = 20,
        offset: Index = 0,
        market: Market | None = None,
    ) -> Result:
        """List an album's tracks, a show's episodes or an audiobook's chapters."""
        children = {"album": "tracks", "show": "episodes", "audiobook": "chapters"}
        path = f"/{collection_type}s/{collection_id}/{children[collection_type]}"
        return spotify().request("GET", path, limit=limit, offset=offset, market=market)
