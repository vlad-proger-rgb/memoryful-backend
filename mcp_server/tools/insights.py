from typing import cast

from fastmcp import Context

from ..schemas import NonNegative
from ..utils.api_client import APIClient


async def get_insights(
    ctx: Context,
    limit: NonNegative = 10,
    offset: NonNegative = 0,
    timestamp: NonNegative | None = None,
    kind: str | None = None,
) -> list[dict[str, object]]:
    """Get the user's AI items for their days, newest first.

    `kind` narrows to "observation" (something the AI noticed) or "suggestion" (something it
    proposed); omit it for both. `timestamp` narrows to one day.
    """
    client = APIClient(ctx)
    params = {"limit": limit, "offset": offset, "timestamp": timestamp, "kind": kind}
    return cast(list[dict[str, object]], await client.get("/insights/", params))
