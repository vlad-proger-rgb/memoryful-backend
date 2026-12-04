import asyncio
import logging
from collections.abc import Coroutine
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, GenerationChunk, LLMResult

from app.constants import TOKENS_PER_PRICE_UNIT
from app.core.database import AsyncSessionLocal
from app.enums import AiUsagePurpose
from app.models import AiUsageEvent, ChatModel

logger = logging.getLogger(__name__)

# Writes started from a cancelled stream outlive its task; this keeps them referenced.
_pending_writes: set[asyncio.Task[None]] = set()


@dataclass
class _Unfinished:
    input_tokens: int
    reply: str = ""


class UsageRecorder(AsyncCallbackHandler):
    """Writes one ai_usage_events row per provider call, in a session of its own, so a
    row survives the caller's transaction rolling back or its stream being dropped.

    A cancelled call never reports usage. Each call is kept until it reports, and
    `record_unfinished` bills whatever is left from what was sent and what streamed back.
    """

    def __init__(self, model: ChatModel, *, user_id: UUID, purpose: AiUsagePurpose) -> None:
        self.user_id = user_id
        self.purpose = purpose
        self.model_id = model.id
        self.input_price = model.input_price or Decimal(0)
        self.cached_input_price = model.cached_input_price or self.input_price
        self.output_price = model.output_price or Decimal(0)
        self._unfinished: dict[UUID, _Unfinished] = {}

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        sent = [message for batch in messages for message in batch]
        tools = (kwargs.get("invocation_params") or {}).get("tools")
        self._unfinished[run_id] = _Unfinished(count_tokens_approximately(sent, tools=tools))

    async def on_llm_new_token(
        self,
        token: str | list[str | dict[str, Any]],
        *,
        chunk: GenerationChunk | ChatGenerationChunk | None = None,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        call = self._unfinished.get(run_id)
        if call is None:
            return
        if chunk is not None:
            call.reply += chunk.text
        elif isinstance(token, str):
            call.reply += token

    async def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        usage = _usage_of(response)
        if usage is None:
            logger.warning("Model %s finished without reporting token usage", self.model_id)
        else:
            await self._record(usage)
        self._unfinished.pop(run_id, None)

    async def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        response = kwargs.get("response")
        usage = _usage_of(response) if isinstance(response, LLMResult) else None
        if usage is not None:
            await self._record(usage)
        elif isinstance(error, (asyncio.CancelledError, GeneratorExit)):
            return
        self._unfinished.pop(run_id, None)

    def record_unfinished(self) -> None:
        """Estimate every call that never reported usage. Not awaited: inside a cancelled
        stream an await never resumes, so each write runs as a task of its own."""
        for call in self._unfinished.values():
            output_tokens = count_tokens_approximately([AIMessage(call.reply)])
            usage = UsageMetadata(
                input_tokens=call.input_tokens,
                output_tokens=output_tokens,
                total_tokens=call.input_tokens + output_tokens,
            )
            _start_write(self._record(usage, is_estimated=True))
        self._unfinished.clear()

    async def _record(self, usage: UsageMetadata, *, is_estimated: bool = False) -> None:
        cached = usage.get("input_token_details", {}).get("cache_read") or 0
        event = AiUsageEvent(
            user_id=self.user_id,
            chat_model_id=self.model_id,
            purpose=self.purpose,
            input_tokens=usage["input_tokens"],
            cached_input_tokens=cached,
            output_tokens=usage["output_tokens"],
            cost_usd=self.cost(usage["input_tokens"], cached, usage["output_tokens"]),
            is_estimated=is_estimated,
        )
        async with AsyncSessionLocal() as db:
            db.add(event)
            await db.commit()

    def cost(self, input_tokens: int, cached_input_tokens: int, output_tokens: int) -> Decimal:
        # LangChain's input_tokens includes cache reads; the details only break it down.
        uncached = input_tokens - cached_input_tokens
        total = (
            uncached * self.input_price
            + cached_input_tokens * self.cached_input_price
            + output_tokens * self.output_price
        )
        return total / TOKENS_PER_PRICE_UNIT


def _usage_of(response: LLMResult) -> UsageMetadata | None:
    for generations in response.generations:
        for generation in generations:
            if not isinstance(generation, ChatGeneration):
                continue
            message = generation.message
            if isinstance(message, AIMessage) and message.usage_metadata:
                return message.usage_metadata
    return None


def _start_write(write: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(write)
    _pending_writes.add(task)
    task.add_done_callback(_finish_write)


def _finish_write(task: "asyncio.Task[None]") -> None:
    _pending_writes.discard(task)
    if task.cancelled():
        logger.warning("An estimated AI usage row was lost: its write was cancelled")
    elif task.exception() is not None:
        logger.error("Could not record an estimated AI usage row", exc_info=task.exception())
