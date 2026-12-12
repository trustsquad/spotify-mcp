from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from .api import Result
from .common import ADD, CHANGE, READ, Index, Limit, Market, NonEmpty, Playable, spotify

ContextURI = Annotated[str, Field(pattern=r"^spotify:(album|artist|playlist):[a-zA-Z0-9]+$")]
TrackURI = Annotated[str, Field(pattern=r"^spotify:track:[a-zA-Z0-9]+$")]


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations=READ)
    def get_devices() -> Result:
        """List Spotify Connect devices, IDs and availability for playback."""
        return spotify().request("GET", "/me/player/devices")

    @mcp.tool(annotations=READ)
    def get_playback_state(market: Market | None = None) -> Result:
        """Get the current device, player settings, item and playback progress."""
        return spotify().request(
            "GET", "/me/player", market=market, additional_types="track,episode"
        )

    @mcp.tool(annotations=READ)
    def get_currently_playing(market: Market | None = None) -> Result:
        """Get the current track or podcast episode and progress in milliseconds."""
        return spotify().request(
            "GET",
            "/me/player/currently-playing",
            market=market,
            additional_types="track,episode",
        )

    @mcp.tool(annotations=READ)
    def get_recently_played(
        limit: Limit = 20,
        after: Index | None = None,
        before: Index | None = None,
        market: Market | None = None,
    ) -> Result:
        """Get recent tracks using at most one exclusive Unix timestamp cursor (milliseconds)."""
        if after is not None and before is not None:
            raise ToolError("Specify either after or before, not both.")
        return spotify().request(
            "GET",
            "/me/player/recently-played",
            limit=limit,
            after=after,
            before=before,
            market=market,
        )

    @mcp.tool(annotations=READ)
    def get_queue() -> Result:
        """Get the currently playing item and upcoming playback queue."""
        return spotify().request("GET", "/me/player/queue")

    @mcp.tool(annotations=ADD)
    def add_to_queue(uri: Playable, device_id: NonEmpty | None = None) -> Result:
        """Queue a track or episode by Spotify URI."""
        return spotify().request("POST", "/me/player/queue", uri=uri, device_id=device_id)

    @mcp.tool(annotations=CHANGE)
    def transfer_playback(device_id: NonEmpty, play: bool = False) -> Result:
        """Transfer to one device from get_devices. Set play to true to start playing."""
        return spotify().request(
            "PUT", "/me/player", body={"device_ids": [device_id], "play": play}
        )

    @mcp.tool(annotations=CHANGE)
    def play(
        context_uri: ContextURI | None = None,
        uris: Annotated[list[TrackURI], Field(min_length=1)] | None = None,
        offset: Index | Playable | None = None,
        position_ms: Index | None = None,
        device_id: NonEmpty | None = None,
    ) -> Result:
        """Resume, play track URIs, or play an album, artist or playlist URI.

        For albums and playlists, offset selects the starting index or item URI.
        """
        if context_uri and uris:
            raise ToolError("Choose either context_uri or uris.")
        body = {"context_uri": context_uri, "uris": uris, "position_ms": position_ms}
        if offset is not None:
            if not context_uri or context_uri.startswith("spotify:artist:"):
                raise ToolError("An offset requires an album or playlist context_uri.")
            body["offset"] = {"position" if isinstance(offset, int) else "uri": offset}
        return spotify().request("PUT", "/me/player/play", device_id=device_id, body=body)

    @mcp.tool(annotations=CHANGE)
    def pause(device_id: NonEmpty | None = None) -> Result:
        """Pause playback."""
        return spotify().request("PUT", "/me/player/pause", device_id=device_id)

    @mcp.tool(annotations=CHANGE)
    def skip(direction: Literal["next", "previous"], device_id: NonEmpty | None = None) -> Result:
        """Skip to the next or previous item."""
        return spotify().request("POST", f"/me/player/{direction}", device_id=device_id)

    @mcp.tool(annotations=CHANGE)
    def seek(position_ms: Index, device_id: NonEmpty | None = None) -> Result:
        """Seek to a position in the current item, in milliseconds."""
        return spotify().request(
            "PUT", "/me/player/seek", position_ms=position_ms, device_id=device_id
        )

    @mcp.tool(annotations=CHANGE)
    def set_repeat(
        state: Literal["track", "context", "off"],
        device_id: NonEmpty | None = None,
    ) -> Result:
        """Repeat one track, repeat the context, or disable repeat."""
        return spotify().request("PUT", "/me/player/repeat", state=state, device_id=device_id)

    @mcp.tool(annotations=CHANGE)
    def set_volume(
        volume_percent: Annotated[int, Field(ge=0, le=100)],
        device_id: NonEmpty | None = None,
    ) -> Result:
        """Set playback volume as a percentage (0–100)."""
        return spotify().request(
            "PUT", "/me/player/volume", volume_percent=volume_percent, device_id=device_id
        )

    @mcp.tool(annotations=CHANGE)
    def set_shuffle(enabled: bool, device_id: NonEmpty | None = None) -> Result:
        """Enable or disable playback shuffle."""
        return spotify().request("PUT", "/me/player/shuffle", state=enabled, device_id=device_id)
