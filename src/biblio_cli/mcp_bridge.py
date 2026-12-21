"""Connect a local stdio MCP client to an authenticated Biblio server."""

import logging
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit


def read_token(path: Path) -> str:
    with path.expanduser().open(encoding="utf-8") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 1024:
            raise ValueError("The token file must be a regular file containing one token.")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError("The token file must be owned by you and readable only by you. Use chmod 600.")
        token = file.read().strip()
    if not token or any(char.isspace() for char in token):
        raise ValueError("The token file must contain one non-empty token.")
    return token


def validate_endpoint(endpoint: str):
    parts = urlsplit(endpoint)
    local = parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if ((parts.scheme != "https" and not local) or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment):
        raise ValueError("Use an HTTPS MCP endpoint without credentials, query parameters or a fragment.")


async def run_bridge(endpoint: str, token: str):
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    logging.getLogger("httpx2").setLevel(logging.WARNING)
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, trust_env=False, timeout=30) as http:
        async with streamable_http_client(endpoint, http_client=http) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=35) as session:
                remote = await session.initialize()

                async def list_tools(_context, params):
                    return await session.list_tools(params=params)

                async def call_tool(_context, params):
                    return await session.call_tool(params.name, params.arguments)

                async def list_resources(_context, params):
                    return await session.list_resources(params=params)

                async def list_templates(_context, params):
                    return await session.list_resource_templates(params=params)

                async def read_resource(_context, params):
                    return await session.read_resource(str(params.uri))

                server = Server(
                    remote.server_info.name,
                    version=remote.server_info.version,
                    instructions=remote.instructions,
                    on_list_tools=list_tools,
                    on_call_tool=call_tool,
                    on_list_resources=list_resources,
                    on_list_resource_templates=list_templates,
                    on_read_resource=read_resource,
                )
                async with stdio_server() as (local_read, local_write):
                    await server.run(local_read, local_write, server.create_initialization_options())
