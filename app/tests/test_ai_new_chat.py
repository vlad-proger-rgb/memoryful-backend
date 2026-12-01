import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from langchain_core.messages import AIMessageChunk
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.services import completions
from app.ai.services.completions import ChatAgent
from app.models import Chat


class EndlessLLM:
    async def astream(self, messages: Any, config: Any = None) -> AsyncIterator[AIMessageChunk]:
        yield AIMessageChunk(content="Once upon")
        await asyncio.Event().wait()
        yield AIMessageChunk(content=" a time")


async def test_cancelled_stream_leaves_no_new_chat(
    db: AsyncSession, user_id: UUID, chat_model_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(completions, "build_chat_model", lambda _model: EndlessLLM())
    first_token = asyncio.Event()

    async def consume() -> None:
        async for event in ChatAgent(db).stream_completion(
            user_id, chat_id=None, model_id=chat_model_id, content="Hello"
        ):
            if event["type"] == "token":
                first_token.set()

    task = asyncio.create_task(consume())
    await asyncio.wait_for(first_token.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    chats = await db.scalar(select(func.count()).select_from(Chat).where(Chat.user_id == user_id))
    assert chats == 0
