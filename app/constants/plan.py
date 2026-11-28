from decimal import Decimal
from typing import NamedTuple

from app.enums import Plan


class PlanLimits(NamedTuple):
    monthly_budget_usd: Decimal


PLAN_LIMITS: dict[Plan, PlanLimits] = {
    Plan.free: PlanLimits(monthly_budget_usd=Decimal("1.00")),
    Plan.paid: PlanLimits(monthly_budget_usd=Decimal("10.00")),
}
