from typing import cast

from fastmcp import Context

from ..utils.api_client import APIClient


async def get_my_ai_usage(ctx: Context) -> dict[str, object]:
    """Get the user's AI spend this month against their plan's monthly budget, in USD,
    and when the budget resets."""
    client = APIClient(ctx)
    return cast(dict[str, object], await client.get("/ai/usage/me"))
