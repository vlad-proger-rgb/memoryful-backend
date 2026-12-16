from typing import Literal, cast

from fastmcp import Context

from ..schemas import NonEmpty, NonNegative
from ..utils.api_client import APIClient


async def get_days(
    ctx: Context,
    limit: NonNegative = 10,
    offset: NonNegative = 0,
    sort_field: NonEmpty | None = None,
    sort_order: NonEmpty | None = None,
    view: Literal["list", "detail"] = "list",
    tag_names: NonEmpty | None = None,
) -> list[dict[str, object]]:
    """Get days from Memoryful API with pagination"""
    client = APIClient(ctx)
    params = {
        "limit": limit,
        "offset": offset,
        "view": view,
        "sortField": sort_field,
        "sortOrder": sort_order,
        "tagNames": tag_names,
    }
    return cast(list[dict[str, object]], await client.get("/days/", params))


async def get_day_by_timestamp(ctx: Context, timestamp: NonNegative) -> dict[str, object]:
    """Get a specific day by UNIX timestamp"""
    client = APIClient(ctx)
    return cast(dict[str, object], await client.get(f"/days/{timestamp}"))


async def get_random_day(
    ctx: Context, timestampStart: NonNegative | None = None, timestampEnd: NonNegative | None = None
) -> dict[str, object]:
    """Get a random day with optional date range"""
    client = APIClient(ctx)
    params = {"timestampStart": timestampStart, "timestampEnd": timestampEnd}
    return cast(dict[str, object], await client.get("/days/random", params))
