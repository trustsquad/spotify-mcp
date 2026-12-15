import argparse
import os
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx
from pydantic import AnyHttpUrl

from .auth import REDIRECT_URI, AuthError, TokenStore


def _serve(args: argparse.Namespace) -> None:
    client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
    if not client_id:
        raise AuthError("Set SPOTIFY_CLIENT_ID before running serve.")
    if not 1 <= args.port <= 65535:
        raise AuthError("--port must be between 1 and 65535.")
    host = "127.0.0.1" if args.host == "localhost" else args.host
    address = f"[{host}]" if ":" in host else host
    url = AnyHttpUrl(args.base_url or f"http://{address}:{args.port}")
    if url.path != "/" or url.query or url.fragment or url.username or url.password:
        raise AuthError("--base-url must be an origin such as https://spotify.example.com.")
    if url.scheme == "http":
        try:
            loopback = ip_address(url.host.strip("[]")).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise AuthError("Spotify requires an HTTPS --base-url outside loopback IP addresses.")

    from .http_auth import SpotifyOAuth
    from .server import create_server

    auth = SpotifyOAuth(
        client_id, str(url).rstrip("/"), args.client_redirect_uri, enable_cimd=args.enable_cimd
    )
    create_server(auth=auth).run(
        transport="http",
        host=host,
        port=args.port,
        path="/mcp",
        allowed_hosts=[url.host],
        stateless_http=True,
        show_banner=False,
        uvicorn_config={"access_log": False},  # Callback URLs contain authorization codes.
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Spotify MCP over stdio (default) or Streamable HTTP."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser(
        "login",
        help=f"Use SPOTIFY_CLIENT_ID and {REDIRECT_URI} to print credentials to stdout",
        description="Sign in with SPOTIFY_CLIENT_ID and print the client ID and secret refresh token.",
    )
    serve = commands.add_parser(
        "serve",
        help="Serve /mcp over HTTP with Spotify OAuth",
        description="Serve /mcp using SPOTIFY_CLIENT_ID and Spotify OAuth. Register /callback.",
    )
    redirect = urlsplit(REDIRECT_URI)
    serve.add_argument(
        "--host", default=redirect.hostname, help="Bind address (default: %(default)s)"
    )
    serve.add_argument(
        "--port", type=int, default=redirect.port, help="Port (default: %(default)s)"
    )
    serve.add_argument(
        "--base-url", help="Public origin behind a proxy, e.g. https://mcp.example.com"
    )
    serve.add_argument(
        "--client-redirect-uri",
        action="append",
        help="Trust an additional MCP client callback URI (repeatable; loopback is built in)",
    )
    serve.add_argument(
        "--disable-cimd",
        dest="enable_cimd",
        action="store_false",
        help="Disable Client ID Metadata Documents (CIMD) and keep dynamic registration at /register",
    )
    args = parser.parse_args()
    if not args.command:
        from .server import mcp

        mcp.run(transport="stdio", show_banner=False)
        return

    try:
        if args.command == "serve":
            _serve(args)
            return
        with httpx.Client(timeout=15) as http:
            tokens = TokenStore.login(http)
        print(f"SPOTIFY_CLIENT_ID={tokens.client_id}")
        print(f"SPOTIFY_REFRESH_TOKEN={tokens.refresh_token}")
    except (AuthError, OSError, httpx.HTTPError, ValueError) as exc:
        parser.exit(1, f"Spotify: {exc}\n")
