from typing import Any
from uuid import UUID

from langchain.agents.middleware import AgentMiddleware

from app.ai.budget import is_over_budget
from app.ai.errors import ChatTurnStoppedError
from app.constants import (
    CHAT_MAX_MODEL_CALLS,
    CHAT_STOPPED_BY_BUDGET,
    CHAT_STOPPED_BY_STEPS,
)
from app.core.database import AsyncSessionLocal


class ChatTurnLimits(AgentMiddleware):
    """Counts the model calls of one turn, so every turn needs its own instance."""

    def __init__(self, user_id: UUID) -> None:
        super().__init__()
        self.user_id = user_id
        self.model_calls = 0

    async def abefore_model(self, state: Any, runtime: Any) -> None:
        if self.model_calls >= CHAT_MAX_MODEL_CALLS:
            raise ChatTurnStoppedError(CHAT_STOPPED_BY_STEPS)
        # The route already checked the budget before the first call.
        if self.model_calls:
            async with AsyncSessionLocal() as db:
                if await is_over_budget(db, self.user_id):
                    raise ChatTurnStoppedError(CHAT_STOPPED_BY_BUDGET)
        self.model_calls += 1
