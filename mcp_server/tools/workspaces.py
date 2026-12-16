from typing import cast

from ..utils.api_client import APIClient


async def get_my_workspace() -> dict[str, object]:
    """Get the current user's workspace settings (backgrounds, etc.)"""
    client = APIClient()
    return cast(dict[str, object], await client.get("/workspaces/me"))
