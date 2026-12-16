from typing import cast

from ..schemas import MonthNumber, NonNegative
from ..utils.api_client import APIClient


async def get_months_by_year(year: NonNegative) -> list[dict[str, object]]:
    """Get all months for a specific year"""
    client = APIClient()
    return cast(list[dict[str, object]], await client.get(f"/months/{year}"))


async def get_month_by_year_and_month_number(
    year: NonNegative, month_number: MonthNumber
) -> dict[str, object]:
    """Get a specific month by ID"""
    client = APIClient()
    return cast(dict[str, object], await client.get(f"/months/{year}/{month_number}"))
