"""Monthly AI spend per user, checked before each AI request against their plan's budget.

The check is soft: a request that starts under budget may finish over it.
"""

import datetime as dt
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import PLAN_LIMITS
from app.enums import Plan
from app.models import AiUsageEvent, User
from app.schemas import AiUsage


def current_period(now: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime]:
    """The UTC calendar month containing `now`, as [start, end)."""
    now = now or dt.datetime.now(dt.UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + dt.timedelta(days=32)).replace(day=1)
    return start, end


async def get_ai_usage(db: AsyncSession, user_id: UUID, now: dt.datetime | None = None) -> AiUsage:
    start, end = current_period(now)
    plan = await db.scalar(select(User.plan).where(User.id == user_id)) or Plan.free
    spent = await db.scalar(
        select(func.coalesce(func.sum(AiUsageEvent.cost_usd), 0)).where(
            AiUsageEvent.user_id == user_id,
            AiUsageEvent.created_at >= start,
            AiUsageEvent.created_at < end,
        )
    )
    return AiUsage(
        plan=plan,
        spent_usd=Decimal(spent or 0),
        budget_usd=PLAN_LIMITS[plan].monthly_budget_usd,
        period_start=start,
        resets_at=end,
    )


async def is_over_budget(db: AsyncSession, user_id: UUID) -> bool:
    return (await get_ai_usage(db, user_id)).is_over_budget
