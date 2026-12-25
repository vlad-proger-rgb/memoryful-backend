"""One chat turn stops at its step, budget, silence and length limits."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.messages.tool import tool_call_chunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import BaseTool, tool
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import streaming
from app.ai.errors import ChatTurnStoppedError
from app.ai.middlewares import turn_limits
from app.ai.services import completions
from app.ai.services.completions import ChatAgent
from app.constants import (
    CHAT_MAX_MODEL_CALLS,
    CHAT_STOPPED_BY_BUDGET,
    CHAT_STOPPED_BY_SILENCE,
    CHAT_STOPPED_BY_STEPS,
)
from app.models import ChatModel


@tool
async def look_up() -> str:
    """Look something up."""
    return "nothing"


class LoopingLLM(BaseChatModel):
    """Asks for a tool on every call, and never answers call number `silent_from`."""

    calls: int = 0
    silent_from: int | None = None

    @property
    def _llm_type(self) -> str:
        return "looping"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "LoopingLLM":
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        raise NotImplementedError

    async def _next_call(self) -> dict[str, Any]:
        self.calls += 1
        if self.calls == self.silent_from:
            await asyncio.Event().wait()
        return {"id": f"call-{self.calls}", "name": "look_up", "args": {}}

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        call = await self._next_call()
        message = AIMessage(content="Looking.", tool_calls=[call])
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        call = await self._next_call()
        chunk = tool_call_chunk(id=call["id"], name=call["name"], args="{}", index=0)
        yield ChatGenerationChunk(
            message=AIMessageChunk(content="Looking.", tool_call_chunks=[chunk])
        )


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> LoopingLLM:
    fake = LoopingLLM()

    async def tools(_token: str) -> list[BaseTool]:
        return [look_up]

    async def under_budget(*_: Any) -> bool:
        return False

    monkeypatch.setattr(completions, "build_chat_model", lambda _model: fake)
    monkeypatch.setattr(completions, "load_mcp_tools", tools)
    monkeypatch.setattr(completions, "usage_recorder", lambda _metadata: None)
    monkeypatch.setattr(completions, "ai_run_config", lambda *_: {})
    monkeypatch.setattr(turn_limits, "is_over_budget", under_budget)
    return fake


async def _stream(db: AsyncSession, user_id: UUID, model_id: UUID) -> list[dict]:
    return [
        event
        async for event in ChatAgent(db).stream_completion(
            user_id, chat_id=None, model_id=model_id, content="Hello", access_token="token"
        )
    ]


async def _stopped_reply(
    db: AsyncSession, user_id: UUID, model_id: UUID, reason: str
) -> list[dict]:
    """The parts of the saved, failed reply."""
    events = await _stream(db, user_id, model_id)
    assert [e["message"] for e in events if e["type"] == "error"] == [reason]
    assert events[-1]["type"] == "done"
    assert events[-1]["status"] == "failed"
    return list(events[-1]["parts"])


async def test_a_model_that_keeps_calling_tools_is_stopped(
    db: AsyncSession,
    user_id: UUID,
    chat_model_id: UUID,
    llm: LoopingLLM,
) -> None:
    parts = await _stopped_reply(db, user_id, chat_model_id, CHAT_STOPPED_BY_STEPS)

    assert llm.calls == CHAT_MAX_MODEL_CALLS
    assert [part["failed"] for part in parts if part["type"] == "tool"] == [
        False
    ] * CHAT_MAX_MODEL_CALLS


async def test_a_turn_stops_when_the_budget_runs_out_midway(
    db: AsyncSession,
    user_id: UUID,
    chat_model_id: UUID,
    llm: LoopingLLM,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def over_after_two_calls(_db: AsyncSession, checked_user: UUID) -> bool:
        assert checked_user == user_id
        return llm.calls >= 2

    monkeypatch.setattr(turn_limits, "is_over_budget", over_after_two_calls)
    await _stopped_reply(db, user_id, chat_model_id, CHAT_STOPPED_BY_BUDGET)

    assert llm.calls == 2


async def test_a_model_that_goes_silent_midway_keeps_the_partial_reply(
    db: AsyncSession,
    user_id: UUID,
    chat_model_id: UUID,
    llm: LoopingLLM,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(streaming, "CHAT_SILENCE_TIMEOUT_SECONDS", 0.5)
    llm.silent_from = 2
    parts = await _stopped_reply(db, user_id, chat_model_id, CHAT_STOPPED_BY_SILENCE)

    assert [part["type"] for part in parts] == ["text", "tool"]


async def test_a_model_that_never_answers_is_not_asked_again(
    db: AsyncSession,
    user_id: UUID,
    chat_model_id: UUID,
    llm: LoopingLLM,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(streaming, "CHAT_SILENCE_TIMEOUT_SECONDS", 0.5)
    llm.silent_from = 1
    with pytest.raises(ChatTurnStoppedError, match=CHAT_STOPPED_BY_SILENCE):
        await _stream(db, user_id, chat_model_id)

    assert llm.calls == 1


@pytest.mark.parametrize(
    ("context_limit", "expected"),
    [(128_000, 51_200), (200_000, 80_000), (2_000_000, 100_000), (None, 100_000)],
)
def test_message_limit_follows_the_context_window(context_limit: int | None, expected: int) -> None:
    assert ChatModel(context_limit=context_limit).max_message_chars == expected


async def test_a_message_over_the_limit_is_refused(
    client: AsyncClient,
    db: AsyncSession,
    auth_headers: dict[str, str],
    chat_model_id: UUID,
    llm: LoopingLLM,
) -> None:
    model = await db.get(ChatModel, chat_model_id)
    assert model is not None
    body = {"modelId": str(chat_model_id), "content": "x" * (model.max_message_chars + 1)}

    response = await client.post("/ai/completions/stream", json=body, headers=auth_headers)
    assert '"type":"error"' in response.text.replace(" ", "")
    assert "too long" in response.text
    assert llm.calls == 0
