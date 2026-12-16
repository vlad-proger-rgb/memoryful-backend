from typing import cast

from fastmcp import Context

from ..schemas import NonEmpty
from ..utils.api_client import APIClient


async def get_trackables(
    ctx: Context, type_id: NonEmpty | None = None, search: NonEmpty | None = None
) -> list[dict[str, object]]:
    """Get trackable items from Memoryful API, optionally filtered by type or search query"""
    client = APIClient(ctx)
    params = {"typeId": type_id, "search": search}
    return cast(list[dict[str, object]], await client.get("/trackables/", params))


async def get_trackable_by_id(ctx: Context, trackable_id: NonEmpty) -> dict[str, object]:
    """Get a specific trackable item by ID"""
    client = APIClient(ctx)
    return cast(dict[str, object], await client.get(f"/trackables/{trackable_id}"))


async def get_trackable_types(ctx: Context) -> list[dict[str, object]]:
    """Get trackable types from Memoryful API"""
    client = APIClient(ctx)
    return cast(list[dict[str, object]], await client.get("/trackable-types/"))


async def get_trackable_type_by_id(ctx: Context, type_id: NonEmpty) -> dict[str, object]:
    """Get a specific trackable type by ID"""
    client = APIClient(ctx)
    return cast(dict[str, object], await client.get(f"/trackable-types/{type_id}"))
