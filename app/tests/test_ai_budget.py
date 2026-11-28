"""Monthly AI budget: spend is summed per UTC month and checked before any AI work."""

import datetime as dt
from decimal import Decimal
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.budget import current_period, get_ai_usage
from app.constants import PLAN_LIMITS
from app.enums import AiUsagePurpose, Plan
from app.models import AiUsageEvent, Day

from .conftest import MakeUser

FREE_BUDGET = PLAN_LIMITS[Plan.free].monthly_budget_usd
TIMESTAMP = 1_767_225_600  # 2026-01-01


async def _spend(
    db: AsyncSession,
    user_id: UUID,
    chat_model_id: UUID,
    usd: Decimal,
    at: dt.datetime | None = None,
) -> None:
    db.add(
        AiUsageEvent(
            user_id=user_id,
            chat_model_id=chat_model_id,
            purpose=AiUsagePurpose.chat,
            input_tokens=1,
            cached_input_tokens=0,
            output_tokens=1,
            cost_usd=usd,
            created_at=at or dt.datetime.now(dt.UTC),
        )
    )
    await db.flush()


@pytest.fixture(autouse=True)
def _no_broker(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    queued: list[tuple] = []
    monkeypatch.setattr("app.routers.days.generate_day_ai.delay", lambda *a, **kw: queued.append(a))
    monkeypatch.setattr(
        "app.routers.week_digests.generate_week_digest.delay", lambda *a, **kw: queued.append(a)
    )
    return queued


def test_every_plan_has_limits() -> None:
    assert set(PLAN_LIMITS) == set(Plan)


def test_period_is_the_utc_calendar_month() -> None:
    start, end = current_period(dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.UTC))
    assert start == dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    assert end == dt.datetime(2027, 1, 1, tzinfo=dt.UTC)


async def test_only_this_months_spend_counts(
    db: AsyncSession, make_user: MakeUser, chat_model_id: UUID
) -> None:
    user, _ = await make_user()
    start, _ = current_period()
    await _spend(db, user.id, chat_model_id, Decimal("5"), at=start - dt.timedelta(seconds=1))
    await _spend(db, user.id, chat_model_id, Decimal("0.25"), at=start)

    usage = await get_ai_usage(db, user.id)
    assert usage.spent_usd == Decimal("0.25")
    assert not usage.is_over_budget


async def test_paid_plan_gets_the_larger_budget(
    db: AsyncSession, make_user: MakeUser, chat_model_id: UUID
) -> None:
    user, _ = await make_user()
    user.plan = Plan.paid
    await _spend(db, user.id, chat_model_id, FREE_BUDGET + 1)

    usage = await get_ai_usage(db, user.id)
    assert usage.budget_usd == PLAN_LIMITS[Plan.paid].monthly_budget_usd
    assert not usage.is_over_budget


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/ai/completions/", {"content": "hi"}),
        ("POST", "/ai/completions/stream", {"content": "hi"}),
        ("POST", "/week-digests/generate", None),
        ("POST", f"/days/{TIMESTAMP}/complete", None),
    ],
)
async def test_over_budget_blocks_ai_routes(
    client: AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    chat_model_id: UUID,
    _no_broker: list[tuple],
    method: str,
    path: str,
    body: dict | None,
) -> None:
    user, headers = await make_user()
    await _spend(db, user.id, chat_model_id, FREE_BUDGET)

    response = await client.request(method, path, json=body, headers=headers)

    assert response.status_code == 429, response.text
    assert "budget" in response.json()["detail"]
    assert _no_broker == []


async def test_under_budget_reaches_the_digest_queue(
    client: AsyncClient, make_user: MakeUser, _no_broker: list[tuple]
) -> None:
    _, headers = await make_user()
    response = await client.post("/week-digests/generate", headers=headers)
    assert response.status_code == 200, response.text
    assert len(_no_broker) == 1


async def test_over_budget_leaves_the_day_incomplete(
    client: AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    chat_model_id: UUID,
    city_id: UUID,
) -> None:
    user, headers = await make_user()
    db.add(Day(timestamp=TIMESTAMP, user_id=user.id, city_id=city_id, content="A walk."))
    await _spend(db, user.id, chat_model_id, FREE_BUDGET)

    response = await client.post(f"/days/{TIMESTAMP}/complete", headers=headers)

    assert response.status_code == 429, response.text
    day = await db.get(Day, (TIMESTAMP, user.id))
    assert day is not None and day.completed_at is None


async def test_usage_endpoint_reports_numbers(
    client: AsyncClient, db: AsyncSession, make_user: MakeUser, chat_model_id: UUID
) -> None:
    user, headers = await make_user()
    await _spend(db, user.id, chat_model_id, Decimal("0.125"))

    response = await client.get("/ai/usage/me", headers=headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["plan"] == Plan.free
    assert data["spentUsd"] == 0.125
    assert data["budgetUsd"] == float(FREE_BUDGET)
    assert "resetsAt" in data


async def test_new_users_start_on_the_free_plan(db: AsyncSession, make_user: MakeUser) -> None:
    user, _ = await make_user()
    await db.refresh(user)
    assert user.plan == Plan.free
