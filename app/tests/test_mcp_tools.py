"""MCP tool schemas are shared across users; the bearer on each tool call never is."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.middleware import Middleware
from fastmcp.utilities.tests import run_server_async

from app.ai import mcp


class _ListingCounter(Middleware):
    def __init__(self) -> None:
        self.listings = 0

    async def on_list_tools(self, context: Any, call_next: Any) -> Any:
        self.listings += 1
        return await call_next(context)


@pytest_asyncio.fixture
async def counter(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_ListingCounter]:
    counter = _ListingCounter()
    server = FastMCP("test", middleware=[counter])

    @server.tool
    def whoami() -> str:
        return get_http_headers(include={"authorization"})["authorization"]

    async with run_server_async(server) as url:
        monkeypatch.setattr(mcp.settings, "mcp_server_url", url)
        monkeypatch.setattr(mcp, "_tool_schemas", None)
        yield counter


@pytest.mark.asyncio
async def test_schemas_are_fetched_once_for_concurrent_users(counter: _ListingCounter) -> None:
    await asyncio.gather(mcp.load_mcp_tools("token-a"), mcp.load_mcp_tools("token-b"))
    await mcp.load_mcp_tools("token-c")

    assert counter.listings == 1


@pytest.mark.asyncio
async def test_each_user_tool_calls_with_its_own_bearer(counter: _ListingCounter) -> None:
    [tool_a] = await mcp.load_mcp_tools("token-a")
    [tool_b] = await mcp.load_mcp_tools("token-b")

    replies = await asyncio.gather(*(tool.ainvoke({}) for tool in (tool_b, tool_a) * 5))

    assert [reply[0]["text"] for reply in replies] == ["Bearer token-b", "Bearer token-a"] * 5
