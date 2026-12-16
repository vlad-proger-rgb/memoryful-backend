import logging
import os
from collections.abc import Mapping
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any

import httpx
from fastmcp import Context
from fastmcp.server.dependencies import get_http_headers

from ..schemas import Msg
from ..settings import MEMORYFUL_API_BASE_URL

logger = logging.getLogger(__name__)

_http_client: httpx.AsyncClient | None = None


def _shared_http_client() -> httpx.AsyncClient:
    """One pool for every user, so the bearer stays per request and no cookie is ever kept."""
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(
            cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
        )
    return _http_client


class APIClient:
    """HTTP client for making requests to the Memoryful API.

    Reads the Authorization header from the incoming MCP HTTP request
    so individual tool functions don't need an access_token parameter.
    """

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.base_url = MEMORYFUL_API_BASE_URL

        if not self.base_url:
            raise ValueError("MEMORYFUL_API_BASE_URL environment variable is required")

    @property
    def headers(self) -> dict[str, str]:
        """Get headers, forwarding the Authorization header from the MCP request.

        Falls back to the MEMORYFUL_ACCESS_TOKEN env var for stdio transports
        (e.g. Claude Desktop) where HTTP headers are not available.
        """
        auth = ""
        try:
            # FastMCP strips `authorization` from get_http_headers() unless it is opted back in.
            mcp_headers = get_http_headers(include={"authorization"})
            auth = mcp_headers.get("authorization", "")
        except Exception as e:
            logger.debug("Failed to get MCP headers: %s", e)
            pass

        if not auth:
            token = os.environ.get("MEMORYFUL_ACCESS_TOKEN", "")
            if token:
                auth = f"Bearer {token}"

        if not auth:
            raise ValueError(
                "No Authorization found. Either set the Authorization header "
                "in your MCP client, or set the MEMORYFUL_ACCESS_TOKEN env var."
            )
        return {
            "Content-Type": "application/json",
            "Authorization": auth,
        }

    async def _make_request(self, method: str, endpoint: str, **kwargs: Any) -> Any:
        """Make an authenticated request to the API"""
        if not endpoint:
            raise ValueError("endpoint cannot be empty")

        endpoint = endpoint.lstrip("/")
        if not endpoint:
            raise ValueError("endpoint cannot be empty after normalization")

        url = f"{self.base_url.rstrip('/')}/{endpoint}"
        await self.ctx.info(f"{method=} {endpoint=}")
        logger.info("%s %s", method, url)

        response = await _shared_http_client().request(method, url, headers=self.headers, **kwargs)
        logger.debug("Response: %s %s", response.status_code, method)
        response.raise_for_status()

        try:
            raw = response.json()
        except Exception as e:
            logger.exception("Failed to parse JSON response from %s", url)
            raise ValueError(f"Invalid JSON response from API: {e!s}") from e

        msg: Msg[object] = Msg.model_validate(raw)
        if msg.data is None:
            logger.debug(
                "API returned null data for %s %s - this may be valid for empty datasets",
                method,
                endpoint,
            )
        return msg.data

    async def get(self, endpoint: str, params: Mapping[str, str | int | None] | None = None) -> Any:
        """Make a GET request to the API, leaving out any param that is None"""
        query = {key: value for key, value in (params or {}).items() if value is not None}
        try:
            return await self._make_request("GET", endpoint, params=query)
        except httpx.HTTPStatusError as e:
            url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}"
            logger.exception(
                "HTTP error on GET %s: %s - %s", url, e.response.status_code, e.response.text
            )
            await self.ctx.error(f"HTTP error {e.response.status_code} on {url}: {e.response.text}")
            raise
        except Exception as e:
            url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}"
            logger.exception("Request failed on GET %s", url)
            await self.ctx.error(f"Request failed on {url}: {e!s}")
            raise
