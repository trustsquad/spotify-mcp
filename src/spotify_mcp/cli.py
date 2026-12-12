import argparse

import httpx

from .auth import REDIRECT_URI, AuthError, TokenStore


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Spotify MCP over stdio using SPOTIFY_CLIENT_ID and SPOTIFY_REFRESH_TOKEN."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser(
        "login",
        help=f"Use SPOTIFY_CLIENT_ID and {REDIRECT_URI} to print credentials to stdout",
        description="Sign in with SPOTIFY_CLIENT_ID and print the client ID and secret refresh token.",
    )
    args = parser.parse_args()
    if not args.command:
        from .server import mcp

        mcp.run(transport="stdio", show_banner=False)
        return

    try:
        with httpx.Client(timeout=15) as http:
            tokens = TokenStore.login(http)
        print(f"SPOTIFY_CLIENT_ID={tokens.client_id}")
        print(f"SPOTIFY_REFRESH_TOKEN={tokens.refresh_token}")
    except (AuthError, OSError, httpx.HTTPError) as exc:
        parser.exit(1, f"Spotify: {exc}\n")
