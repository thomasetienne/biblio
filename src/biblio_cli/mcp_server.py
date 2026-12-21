"""Expose Biblio through MCP over stdio or Streamable HTTP."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from hmac import compare_digest
from importlib.metadata import version
import logging
import os
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx

from .catalogue import canonical_isbn
from .downloads import DOWNLOADS
from .open_files import download_open
from .sources import search_books as catalogue_search
from .remote_downloads import RESOURCE_LIMIT, RemoteDownloads


def create_server(download_directory: Path | None, remote: RemoteDownloads | None = None, oauth=None):
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
    from pydantic import Field

    # The upstream client can log the full search URL, including the query.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    instructions = "Search independent bibliographic catalogues by title, author or ISBN. A result identifies a source and its access status."
    if download_directory is not None or remote is not None:
        instructions += " Download only when the user asks. Use the source_id of an open ebook; online reading and loans use provider links."
    if remote is not None:
        instructions += " Downloads run in the background. Call download_status with the returned job ID."
    server = MCPServer(
        "Biblio", instructions=instructions, version=version("biblio-cli"),
        auth=oauth.settings if oauth is not None else None, auth_server_provider=oauth,
    )

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def search_books(
        query: Annotated[str, Field(min_length=1, max_length=200)],
        language: Annotated[str, Field(pattern=r"^[a-zA-Z]{2,3}$")] | None = None,
        format: Annotated[str, Field(pattern=r"^[a-zA-Z0-9]{1,12}$")] | None = None,
        limit: Annotated[int, Field(ge=1, le=20)] = 10,
    ) -> dict[str, list[dict[str, Any]]]:
        """Find books by title, author or ISBN. Language and format accept values such as fr and epub."""
        query = query.strip()
        if not query:
            raise ToolError("Give a title, author or ISBN.")

        try:
            result = await asyncio.to_thread(catalogue_search, query, lang=language.lower() if language else None,
                                             ext=format.lower() if format else None, limit=limit)
            if remote is not None:
                logging.getLogger("uvicorn.error").info("Biblio MCP search_books completed (%d results)", len(result["books"]))
            return result
        except (RuntimeError, OSError, httpx.HTTPError) as error:
            raise ToolError(str(error)) from error

    if download_directory is None and remote is None:
        return server

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    async def download_book(
        md5: Annotated[str, Field(pattern=r"^[0-9a-fA-F]{32}$")] | None = None,
        isbn: Annotated[str, Field(max_length=32)] | None = None,
        format: Annotated[str, Field(pattern=r"^[a-zA-Z0-9]{1,12}$")] | None = None,
        source_id: Annotated[str, Field(pattern=r"^(?:gutenberg:[0-9]+|doab:[0-9a-f]{24}|openlibrary:OL[0-9]+[MW])$")] | None = None,
    ) -> dict[str, str]:
        """Retrieve an authorised open file by source_id; legacy MD5 requires an exact ISBN."""
        if bool(md5) == bool(source_id):
            raise ToolError("Choose exactly one source_id or legacy MD5.")
        identifier = source_id or md5.lower()
        edition = canonical_isbn(isbn) if isbn is not None else None
        if isbn is not None and edition is None:
            raise ToolError("Give a valid ISBN-10 or ISBN-13.")
        if md5 and not edition:
            raise ToolError("Legacy MD5 requires an exact ISBN. Choose an open source_id from search.")
        extension = format.lower() if format else None
        if remote is not None:
            try:
                job_id = remote.submit(identifier, edition, extension)
            except RuntimeError as error:
                raise ToolError(str(error)) from error
            return {"job_id": job_id, "status": "pending"}

        try:
            result = await asyncio.to_thread(download_open, identifier, download_directory, isbn=edition, ext=extension)
        except (httpx.HTTPError, OSError, RuntimeError) as error:
            raise ToolError(str(error)) from error
        if result.path is None or result.md5 is None:
            raise ToolError(f"The download ended without a file (exit code {result.status}).")
        return {"path": str(result.path), "md5": result.md5, "sha256": result.sha256,
                "format": result.format, "source_id": result.source_id}

    if remote is not None:
        @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
        def download_status(job_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{32}$")]) -> dict[str, str]:
            """Poll a download. When ready, return a temporary download URL and an MCP resource when available."""
            try:
                return remote.details(job_id)
            except KeyError as error:
                raise ToolError("This download is unknown or has expired.") from error

        @server.resource("biblio://download/{job_id}", mime_type="application/octet-stream")
        async def downloaded_book(job_id: str) -> bytes:
            """Read the verified file through MCP. Larger files are available via the download URL."""
            try:
                path = remote.ready_file(job_id)
                if path.stat().st_size <= RESOURCE_LIMIT:
                    return await asyncio.to_thread(path.read_bytes)
            except (KeyError, OSError) as error:
                raise ValueError("This download is unavailable or has expired.") from error
            raise ValueError("Use the temporary download URL for this file.")

    return server


def create_remote_app(server, remote: RemoteDownloads, token: str, host: str, oauth=None):
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import FileResponse, PlainTextResponse

    app = server.streamable_http_app(host=host, stateless_http=True, json_response=True)
    mcp_lifespan = app.router.lifespan_context
    expected = f"Bearer {token}".encode()

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with mcp_lifespan(app):
                yield
        finally:
            await remote.close()

    app.router.lifespan_context = lifespan

    async def authenticate(request, call_next):
        if not request.url.path.startswith("/files/"):
            supplied = request.headers.get("authorization", "").encode()
            if not compare_digest(supplied, expected):
                return PlainTextResponse("Authentication required.", status_code=401, headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)

    async def serve_download(request):
        try:
            path = remote.ready_file(request.path_params["job_id"])
        except KeyError:
            return PlainTextResponse("File unavailable or expired.", status_code=404)
        return FileResponse(path, filename=path.name, headers={"Cache-Control": "no-store"})

    if oauth is None:
        app.add_middleware(BaseHTTPMiddleware, dispatch=authenticate)
    else:
        from starlette.staticfiles import StaticFiles

        from .consent import ASSETS
        from .oauth import OAuthResource

        app.add_middleware(OAuthResource, resource=oauth.resource)
        app.mount("/oauth/assets", StaticFiles(directory=ASSETS), name="consent_assets")
        app.add_route("/oauth/approve/{approval}", oauth.approve, methods=["GET", "POST"])
        if oauth.firebase is not None:
            app.add_route("/__/auth/{asset}", oauth.firebase.auth_helper, methods=["GET", "POST"])
    app.add_route("/files/{job_id}", serve_download, methods=["GET"])
    return app


def entrypoint() -> int:
    parser = argparse.ArgumentParser(prog="biblio-mcp", description=__doc__)
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--output-dir", type=Path, help="Destination for stdio downloads")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP listen address")
    parser.add_argument("--port", type=int, default=os.environ.get("PORT", "8080"), help="HTTP listen port")
    parser.add_argument("--connect", metavar="URL", help="Use stdio to connect to an existing HTTP MCP server")
    parser.add_argument("--token-file", type=Path, help="Read the remote MCP bearer token from this private file")
    args = parser.parse_args()
    if args.transport == "http" and args.output_dir is not None:
        parser.error("--output-dir applies to stdio downloads.")
    if args.connect or args.token_file:
        if not args.connect or args.token_file is None or args.transport != "stdio" or args.output_dir is not None:
            parser.error("Use --connect URL with --token-file PATH in stdio mode.")
        from .mcp_bridge import read_token, run_bridge, validate_endpoint

        try:
            validate_endpoint(args.connect)
            bearer = read_token(args.token_file)
            asyncio.run(run_bridge(args.connect, bearer))
        except (OSError, ValueError) as error:
            parser.exit(1, f"biblio-mcp: {error}\n")
        except ModuleNotFoundError as error:
            if error.name not in {"mcp", "httpx2"}:
                raise
            parser.error("Install the MCP extra with biblio-cli[mcp].")
        return 0
    directory = (args.output_dir or DOWNLOADS) if args.transport == "stdio" else None
    token = os.environ.get("BIBLIO_REMOTE_TOKEN", "") if args.transport == "http" else ""
    remote = None
    oauth = None
    if token:
        domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
        url = os.environ.get("BIBLIO_PUBLIC_URL") or (f"https://{domain}" if domain else "")
        parsed = urlsplit(url)
        local = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
        if len(token) < 24 or any(character.isspace() for character in token):
            parser.error("BIBLIO_REMOTE_TOKEN must be at least 24 characters without spaces.")
        if ((parsed.scheme != "https" and not local) or not parsed.hostname or parsed.username
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            parser.error("Set BIBLIO_PUBLIC_URL to an HTTPS origin for remote downloads.")
        remote = RemoteDownloads(url)
        login_secret = os.environ.get("BIBLIO_OAUTH_LOGIN_SECRET", "")
        oauth_db = os.environ.get("BIBLIO_OAUTH_DB", "")
        if login_secret or oauth_db:
            from .firebase_identity import FirebaseIdentity
            from .oauth import BiblioOAuth

            try:
                firebase = FirebaseIdentity.from_env()
            except ValueError as error:
                parser.error(str(error))
            if not oauth_db or (firebase is None and (len(login_secret) < 32 or login_secret == token)):
                parser.error("Set BIBLIO_OAUTH_DB and configure Firebase or a dedicated private code.")
            retry_url = os.environ.get("BIBLIO_CHATGPT_PLUGIN_URL", "https://chatgpt.com/plugins")
            retry = urlsplit(retry_url)
            if (retry.scheme != "https" or retry.netloc != "chatgpt.com" or retry.query or retry.fragment
                    or not (retry.path == "/plugins" or retry.path.startswith("/plugins/"))):
                parser.error("BIBLIO_CHATGPT_PLUGIN_URL must point to a ChatGPT plugin page.")
            oauth = BiblioOAuth(url, Path(oauth_db), login_secret, token, firebase=firebase, retry_url=retry_url)
    try:
        server = create_server(directory, remote, oauth)
    except ModuleNotFoundError as error:
        if error.name != "mcp":
            raise
        parser.error("Install the MCP extra with biblio-cli[mcp].")
    if remote is not None:
        import uvicorn

        uvicorn.run(create_remote_app(server, remote, token, args.host, oauth), host=args.host, port=args.port, access_log=False)
    elif args.transport == "http":
        server.run(
            transport="streamable-http", host=args.host, port=args.port,
            stateless_http=True, json_response=True,
        )
    else:
        server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(entrypoint())
