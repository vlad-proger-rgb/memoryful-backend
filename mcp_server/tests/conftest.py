import os
from collections.abc import Generator
from unittest.mock import patch

import pytest

# Set env before any mcp_server imports
os.environ.setdefault("MEMORYFUL_API_BASE_URL", "http://testserver")

_TEST_TOKEN = "test-access-token"


@pytest.fixture(autouse=True)
def _mock_mcp_headers() -> Generator[None]:
    """Auto-mock get_http_headers so APIClient picks up the Authorization header."""
    with patch(
        "mcp_server.utils.api_client.get_http_headers",
        return_value={"authorization": f"Bearer {_TEST_TOKEN}"},
    ):
        yield


def api_url(path: str) -> str:
    """Build a full URL for the test API server."""
    base = os.environ["MEMORYFUL_API_BASE_URL"].rstrip("/")
    return f"{base}/{path.lstrip('/')}"
