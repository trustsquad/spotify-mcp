import json

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from spotify_mcp.server import create_server


@pytest.fixture
async def session(monkeypatch):
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "client")
    monkeypatch.setenv("SPOTIFY_REFRESH_TOKEN", "refresh")
    requests = []
    responses = []

    def handle(request):
        if request.url.host == "accounts.spotify.com":
            return httpx.Response(200, json={"access_token": "test-token", "expires_in": 3600})
        assert request.url.host == "api.spotify.com"
        assert request.headers["authorization"] == "Bearer test-token"
        requests.append(request)
        return responses.pop(0)

    async with Client(create_server(transport=httpx.MockTransport(handle))) as client:
        yield client, requests, responses


async def test_search_and_batch_lookup(session):
    client, requests, responses = session
    results = {"tracks": {"items": [{"id": "abc"}]}}
    responses.extend(
        [
            httpx.Response(200, json=results),
            httpx.Response(200, json={"tracks": [{"id": "abc"}, None]}),
        ]
    )
    query = "artist:Björk & friends"
    found = await client.call_tool("search", {"query": query, "types": ["track", "album"]})
    assert found.structured_content == results
    assert requests[0].url.params["q"] == query
    assert requests[0].url.params["type"] == "track,album"
    assert "market" not in requests[0].url.params
    batch = await client.call_tool(
        "get_catalog_items", {"item_type": "track", "ids": ["abc", "def"]}
    )
    assert batch.structured_content == {"items": [{"id": "abc"}, None]}
    assert requests[1].url.path == "/v1/tracks"
    assert requests[1].url.params["ids"] == "abc,def"


async def test_library_uris_and_array_response(session):
    client, requests, responses = session
    uris = ["spotify:track:abc", "spotify:artist:def"]
    responses.extend([httpx.Response(200, json=[True, False]), httpx.Response(200)])
    checked = await client.call_tool("check_library", {"uris": uris})
    assert checked.structured_content == {"items": [True, False]}
    await client.call_tool("save_to_library", {"uris": uris})
    assert requests[1].method == "PUT"
    assert requests[1].url.path == "/v1/me/library"
    assert requests[1].url.params["uris"] == ",".join(uris)
    assert requests[1].content == b""


async def test_playlist_mutations_preserve_zero_false_and_empty_values(session):
    client, requests, responses = session
    responses.extend(httpx.Response(200, json={"snapshot_id": "next"}) for _ in range(4))
    playlist = {"playlist_id": "abc"}
    uris = ["spotify:episode:test"]
    await client.call_tool("update_playlist", {**playlist, "public": False, "description": ""})
    await client.call_tool("add_playlist_items", {**playlist, "uris": uris, "position": 0})
    await client.call_tool("remove_playlist_items", {**playlist, "uris": uris, "snapshot_id": "v1"})
    await client.call_tool("replace_playlist_items", {**playlist, "uris": []})
    assert json.loads(requests[0].content) == {"public": False, "description": ""}
    assert all(r.url.path == "/v1/playlists/abc/items" for r in requests[1:])
    assert [r.method for r in requests[1:]] == ["POST", "DELETE", "PUT"]
    assert json.loads(requests[1].content) == {"uris": uris, "position": 0}
    assert json.loads(requests[2].content) == {"items": [{"uri": uris[0]}], "snapshot_id": "v1"}
    assert json.loads(requests[3].content) == {"uris": []}


@pytest.mark.parametrize("ack", [httpx.Response(204), httpx.Response(200, content=b"command-id")])
async def test_playback_no_content_and_context_start(session, ack):
    client, requests, responses = session
    responses.extend([httpx.Response(204), ack])
    state = await client.call_tool("get_playback_state", {})
    assert state.structured_content == {"is_playing": False, "item": None}
    result = await client.call_tool(
        "play",
        {
            "context_uri": "spotify:album:abc",
            "offset": 0,
            "position_ms": 500,
            "device_id": "device",
        },
    )
    assert result.structured_content == {"success": True}
    assert requests[1].url.params["device_id"] == "device"
    assert json.loads(requests[1].content) == {
        "context_uri": "spotify:album:abc",
        "offset": {"position": 0},
        "position_ms": 500,
    }


@pytest.mark.parametrize(
    "tool, arguments",
    [
        ("get_playlist", {"playlist_id": "../me"}),
        ("get_recently_played", {"after": 0, "before": 100}),
        ("search", {"query": "jazz", "offset": 999, "limit": 2}),
        ("play", {"context_uri": "spotify:album:abc", "uris": ["spotify:track:def"]}),
        ("set_volume", {"volume_percent": 101}),
        ("save_to_library", {"uris": ["spotify:track:abc"] * 41}),
        ("add_playlist_items", {"playlist_id": "abc", "uris": ["spotify:album:x"]}),
    ],
)
async def test_invalid_inputs_never_reach_spotify(session, tool, arguments):
    client, requests, _ = session
    with pytest.raises(ToolError):
        await client.call_tool(tool, arguments)
    assert not requests


async def test_rate_limit_retry_and_quota_cooldown(session):
    client, requests, responses = session
    responses.extend(
        [
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(
                429, headers={"Retry-After": "60"}, json={"error": {"reason": "QUOTA_EXCEEDED"}}
            ),
            httpx.Response(200, json={"id": "listener"}),
        ]
    )
    for artist in ("abc", "def"):
        with pytest.raises(ToolError, match="quota exceeded"):
            await client.call_tool("get_artist_albums", {"artist_id": artist})
    assert len(requests) == 2
    assert (await client.call_tool("get_profile", {})).structured_content["id"] == "listener"


async def test_player_failure_is_actionable(session):
    client, _, responses = session
    responses.append(httpx.Response(404, json={"error": {"message": "No active device"}}))
    with pytest.raises(ToolError, match="No active device.*get_devices"):
        await client.call_tool("pause", {})
