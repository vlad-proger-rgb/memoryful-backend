import pytest
import respx
from fastmcp import Context
from httpx import Response

from ..tools.ai_usage import get_my_ai_usage
from .conftest import api_url


@pytest.mark.asyncio
@respx.mock
async def test_get_my_ai_usage(ctx: Context) -> None:
    usage = {"plan": "free", "spentUsd": 0.25, "budgetUsd": 1.0}
    respx.get(api_url("/ai/usage/me")).mock(
        return_value=Response(200, json={"code": 200, "msg": "ok", "data": usage})
    )

    assert await get_my_ai_usage(ctx) == usage
