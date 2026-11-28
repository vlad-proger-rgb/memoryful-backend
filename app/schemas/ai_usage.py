import datetime as dt
from decimal import Decimal
from typing import Annotated

from fastapi_camelcase import CamelModel
from pydantic import PlainSerializer

from app.enums import Plan

# Pydantic writes Decimal as a JSON string; the frontend reads these as numbers.
Usd = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]


class AiUsage(CamelModel):
    plan: Plan
    spent_usd: Usd
    budget_usd: Usd
    period_start: dt.datetime
    resets_at: dt.datetime

    @property
    def is_over_budget(self) -> bool:
        return self.spent_usd >= self.budget_usd
