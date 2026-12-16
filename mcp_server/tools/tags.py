from typing import cast

from ..schemas import NonEmpty
from ..utils.api_client import APIClient


async def get_tags() -> list[dict[str, object]]:
    """Get tags from Memoryful API"""
    client = APIClient()
    return cast(list[dict[str, object]], await client.get("/tags/"))


async def get_tag_by_id(tag_id: NonEmpty) -> dict[str, object]:
    """Get a specific tag by ID"""
    client = APIClient()
    return cast(dict[str, object], await client.get(f"/tags/{tag_id}"))
