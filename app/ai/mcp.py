"""MCP tool loading for the in-app agent, forwarding the user's bearer per request.

The tool schemas are fetched once per process. The bearer lives only in each request's
MCP client, so the LangChain tools are rebuilt per user and never shared.
"""

import asyncio
from typing import TYPE_CHECKING, Any

from app.core.settings import get_settings

if TYPE_CHECKING:
    from fastmcp import Client
    from langchain_core.tools import BaseTool
    from mcp.types import Tool

settings = get_settings()

_TIMEOUT_SECONDS = 30

_tool_schemas: list["Tool"] | None = None
_tool_schemas_lock = asyncio.Lock()


def _client(access_token: str) -> "Client[Any]":
    from fastmcp import Client

    return Client(settings.mcp_server_url, auth=access_token, timeout=_TIMEOUT_SECONDS)


async def _get_tool_schemas(client: "Client[Any]") -> list["Tool"]:
    global _tool_schemas
    if _tool_schemas is None:
        async with _tool_schemas_lock:
            if _tool_schemas is None:
                async with client:
                    _tool_schemas = await client.list_tools()
    return _tool_schemas


async def load_mcp_tools(access_token: str) -> list["BaseTool"]:
    """Load the Memoryful MCP tools for a request, bound to the user's bearer."""
    from langchain.mcp import as_langchain_tool

    client = _client(access_token)
    return [await as_langchain_tool(schema, client) for schema in await _get_tool_schemas(client)]
