# Spotify MCP

A local [FastMCP](https://github.com/PrefectHQ/fastmcp) server for the
[Spotify Personal Web API](https://developer.spotify.com/personal/documentation/web-api).
It runs over stdio and exposes 36 typed tools covering the 55 operations in
Spotify's [Personal OpenAPI spec](https://developer.spotify.com/reference/web-api/open-api-schema-personal.yaml).

## Set up

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), which includes `uvx`.

2. Open the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
   Create or select a Personal app with Web API access. Under **Settings → Redirect URIs**,
   add and save this exact address:

   ```text
   http://127.0.0.1:8888/callback
   ```

   The app owner needs Premium. Other users must be added under **User Management**.
   Playback control requires Premium on the signed-in account.

3. Copy the app's **Client ID** and run this once from the project directory:

   ```sh
   SPOTIFY_CLIENT_ID=YOUR_CLIENT_ID uvx --from . spotify-mcp login
   ```

   Approve access in your browser. Login uses OAuth with PKCE and prints two
   `NAME=value` lines for your MCP client's environment settings. The refresh
   token is secret; keep it out of chat, source control and command arguments.

## Configure Lumo Desktop

In [Lumo Desktop](https://proton.me/support/lumo-connectors), open **Customize →
Connectors → Add MCP server** and choose a local **stdio** server. Use these settings:

| Setting | Value |
| --- | --- |
| Command | Absolute path from `which uvx` |
| Arguments (three separate entries) | `--from`, `/absolute/path/to/spotify-mcp`, `spotify-mcp` |
| Environment: `SPOTIFY_CLIENT_ID` | Client ID printed above |
| Environment: `SPOTIFY_REFRESH_TOKEN` | Refresh token printed above |

Use the full path to this checkout as the `--from` source. Connect the server
and call `get_profile` with `{}` to verify the credentials.

The server reads credentials only from the two required environment variables.
It gets an access token on the first tool call and refreshes it in memory.
It never reads or writes a token file. If Spotify rotates the refresh token, the new
one works until the server exits. If a restart fails to authenticate, or the grant
[expires or is revoked](https://developer.spotify.com/personal/documentation/web-api/concepts/refresh-tokens),
repeat `login`, replace the refresh token in the connector and reconnect.

## Tools

| Area | Tools |
| --- | --- |
| Catalog | `search`, `get_catalog_items`, `get_artist_albums`, `get_collection_items` |
| Profile and library | `get_profile`, `get_top_items`, `get_followed_artists`, `get_saved_items`, `check_library`, `save_to_library`, `remove_from_library` |
| Playlists | `list_playlists`, `get_playlist`, `get_playlist_items`, `create_playlist`, `update_playlist`, `add_playlist_items`, `remove_playlist_items`, `replace_playlist_items`, `reorder_playlist_items`, `get_playlist_cover`, `upload_playlist_cover` |
| Listening | `get_devices`, `get_playback_state`, `get_currently_playing`, `get_recently_played`, `get_queue` |
| Playback | `play`, `pause`, `skip`, `seek`, `set_volume`, `set_repeat`, `set_shuffle`, `transfer_playback`, `add_to_queue` |

### Example calls

| Tool | Arguments |
| --- | --- |
| `search` | `{"query":"artist:Miles Davis year:1959","types":["album","track"],"limit":3}` |
| `get_top_items` | `{"item_type":"artists","time_range":"short_term","limit":5}` |
| `get_playlist_items` | `{"playlist_id":"PLAYLISTID","limit":10,"offset":0}` |
| `create_playlist` | `{"name":"Evening listening"}` |
| `add_playlist_items` | `{"playlist_id":"PLAYLISTID","uris":["spotify:track:TRACKID"]}` |
| `play` | `{"context_uri":"spotify:playlist:PLAYLISTID","offset":0}` |

Use the `id` and `uri` fields from results in place of the placeholders. Positions
are zero-based; times are in milliseconds. Playlists are private by default.
`replace_playlist_items` overwrites the playlist, and an empty list clears it.
Player commands target the active device unless you pass a `device_id` from `get_devices`.

Tools return structured JSON. Array responses are wrapped in `items`; catalog lookups
also return `items` for a single ID. Empty writes return `{"success":true}`.
When no playback is active, an empty player response becomes `{"is_playing":false,"item":null}`.

## Account and troubleshooting

- To disconnect, remove the connector's credentials. To revoke access, visit
  [Spotify account apps](https://www.spotify.com/account/apps/).
- **401:** Run the login command again if authorization expires or is revoked.
  **403:** Check Premium, the app's user list and granted permissions.
  **404:** For playback, open Spotify and select a device. Spotify-owned editorial
  playlists may not expose their items to Personal apps.
- **429:** Short rate limits are retried at most twice using `Retry-After`.
  Quota errors are returned immediately and the affected endpoint is paused in
  that server process for the specified interval.

Spotify's [Developer Terms](https://developer.spotify.com/personal/documentation/terms)
and [Design Guidelines](https://developer.spotify.com/personal/documentation/design)
apply to clients using the results. Spotify's [agent guide](https://developer.spotify.com/personal/documentation/web-api/tutorials/building-with-ai)
prohibits feeding Spotify content into AI models. Use a client that keeps that
content out of model context.

## Development

```sh
uv sync --locked
uv run pytest
uv run ruff check
uv run ruff format --check
```

Tests use a FastMCP client, mocked Spotify HTTP responses and a local loopback
callback. They need no Spotify credentials.

## License

[MIT](LICENSE)
