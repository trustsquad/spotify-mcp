# Spotify MCP

A [FastMCP](https://github.com/PrefectHQ/fastmcp) server for the
[Spotify Personal Web API](https://developer.spotify.com/personal/documentation/web-api).
It runs over stdio or Streamable HTTP and exposes 36 typed tools covering the 55 operations in
Spotify's [Personal OpenAPI spec](https://developer.spotify.com/reference/web-api/open-api-schema-personal.yaml).

## Set up

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), which includes `uvx`,
   or use [Docker](#docker) for HTTP.

2. Open the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
   Create or select a Personal app with Web API access. Under **Settings → Redirect URIs**,
   add and save this exact address:

   ```text
   http://127.0.0.1:8888/callback
   ```

   The app owner needs Premium. Other users must be added under **User Management**.
   Playback control requires Premium on the signed-in account.

3. Copy the app's **Client ID** and choose a transport below. Use HTTP to sign
   in from your MCP client, or stdio to launch a local process with a refresh token.

## Streamable HTTP

Start the server with the client ID alone:

```sh
SPOTIFY_CLIENT_ID=YOUR_CLIENT_ID uvx --from git+https://github.com/trustsquad/spotify-mcp.git spotify-mcp serve
```

In your MCP client, add **`http://127.0.0.1:8888/mcp`** as a Streamable HTTP
server. Connect and approve access on Spotify's sign-in page. Call `get_profile`
with `{}` to verify the account. Each connection uses its own Spotify OAuth
grant. There is no separate `login` step or `SPOTIFY_REFRESH_TOKEN` setting for HTTP.

FastMCP stores encrypted OAuth sessions and client registrations on disk under
`oauth-proxy/` and the signing key under `spotify-mcp/` in its user data directory.
Set `FASTMCP_HOME` to choose a private, persistent directory. Keep both directories
across restarts so clients can reconnect and refresh their tokens.

Use `--host` and `--port` to change the listener. Behind an HTTPS reverse proxy,
set `--base-url https://mcp.example.com` and forward the entire origin, including
the discovery and OAuth routes. Register the exact public URL ending in
`/callback` with Spotify, and connect clients to the URL ending in `/mcp`.
Local MCP client callbacks are allowed by default. For a hosted client, pass
its trusted callback as `--client-redirect-uri https://client.example.com/callback`
(repeatable).

Client ID Metadata Documents (CIMD) are enabled by default. If a client's metadata
URL resolves to a private address, add `--disable-cimd` to `spotify-mcp serve`
so compatible clients can use Dynamic Client Registration (DCR) at `/register`.
Keep `--client-redirect-uri` for hosted callbacks.

### Docker

The image starts the HTTP server on port `8888`. Mount a named volume at
`/data` to keep the signing key and OAuth sessions across container replacements.

```sh
docker run --rm -p 127.0.0.1:8888:8888 \
  -e SPOTIFY_CLIENT_ID=YOUR_CLIENT_ID \
  -v spotify-mcp-data:/data \
  ghcr.io/trustsquad/spotify-mcp:latest
```

Connect to `http://127.0.0.1:8888/mcp`. Behind a reverse proxy, append
`--base-url https://mcp.example.com` after the image name and register
`https://mcp.example.com/callback` with Spotify. The container runs as UID
`10001`, which needs write access to `/data` if you use a bind mount.

GitHub Actions builds Linux AMD64 and ARM64 images on pull requests to `main`.
Pushes to `main` publish `latest` to GHCR, and Git tags matching `v*` publish
the matching image tag. Both also publish a `sha-<short-commit>` tag.

## Stdio (default)

Run this once to sign in:

```sh
SPOTIFY_CLIENT_ID=YOUR_CLIENT_ID uvx --from git+https://github.com/trustsquad/spotify-mcp.git spotify-mcp login
```

Approve access in your browser. Login uses OAuth with PKCE and prints two
`NAME=value` lines for your MCP client's environment settings. The refresh
token is secret; keep it out of chat, source control and command arguments.

Add a local **stdio** server to your MCP client. Use the two values printed by
`login` for the environment variables. For clients that use `mcpServers`, the
configuration looks like this:

```json
{
  "mcpServers": {
    "spotify": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/trustsquad/spotify-mcp.git", "spotify-mcp"],
      "env": {
        "SPOTIFY_CLIENT_ID": "YOUR_CLIENT_ID",
        "SPOTIFY_REFRESH_TOKEN": "YOUR_REFRESH_TOKEN"
      }
    }
  }
}
```

If your client can't find `uvx`, set `command` to the absolute path returned by
`which uvx`. Connect to the server and call `get_profile` with `{}` to verify
the credentials.

The stdio server reads credentials only from the two required environment variables.
It gets an access token on the first tool call and refreshes it in memory.
It never reads or writes a token file. If Spotify rotates the refresh token, the new
one works until the server exits. If a restart fails to authenticate, or the grant
[expires or is revoked](https://developer.spotify.com/personal/documentation/web-api/concepts/refresh-tokens),
repeat `login`, update the refresh token in your MCP client and reconnect.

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

- To disconnect, remove the credentials from your MCP client. To revoke access, visit
  [Spotify account apps](https://www.spotify.com/account/apps/).
- **401:** Reconnect and authorize in your MCP client for HTTP. For stdio, run
  `login` again and update the refresh token.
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
