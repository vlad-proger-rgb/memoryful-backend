import asyncio
import datetime as dt
import logging
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.context import ChatContextBuilder
from app.ai.mcp import load_mcp_tools
from app.ai.schemas import AiRunMetadata
from app.ai.services.chats import ChatStore
from app.ai.tracing import ai_run_config, usage_recorder
from app.ai.utils import build_chat_model, get_default_chat_model
from app.constants import CHAT_STOPPED_EARLY, CHAT_STOPPED_EARLY_NOTE, CHAT_TITLE_MAX_LEN
from app.enums import AiRunName, AiRunTrigger, AiUsagePurpose, ChatRole, MessageStatus
from app.models import Chat, ChatMessage
from app.schemas import MessagePart, MessageSchema, TextPart, ToolPart

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
    from langchain_core.runnables import RunnableConfig

logger = logging.getLogger(__name__)


def _derive_title(content: str) -> str:
    stripped = " ".join(content.strip().split())
    if len(stripped) <= CHAT_TITLE_MAX_LEN:
        return stripped or "New chat"
    return stripped[:CHAT_TITLE_MAX_LEN].rstrip() + "..."


def _add_message(
    chat: Chat,
    role: ChatRole,
    parts: list[MessagePart],
    model_id: UUID | None = None,
    status: MessageStatus = MessageStatus.complete,
) -> MessageSchema:
    """Queue a message on the chat; `persist` saves it."""
    message = MessageSchema(
        role=role, parts=parts, status=status, created_at=dt.datetime.now(dt.UTC)
    )
    chat.messages.append(
        ChatMessage(
            role=role,
            parts=[part.model_dump(mode="json") for part in parts],
            status=status,
            created_at=message.created_at,
            model_id=model_id,
        )
    )
    return message


def _history(chat: Chat) -> list[dict[str, str]]:
    history = []
    for message in (MessageSchema.model_validate(message) for message in chat.messages):
        content = "\n\n".join(part.text for part in message.parts if isinstance(part, TextPart))
        if message.status == MessageStatus.failed:
            content += CHAT_STOPPED_EARLY_NOTE
        history.append({"role": message.role, "content": content})
    return history


def _tool_parts(message: "AIMessage") -> list[ToolPart]:
    return [
        ToolPart(id=call["id"], name=call["name"], args=call["args"]) for call in message.tool_calls
    ]


def _mark_failed(parts: list[MessagePart], call_ids: set[str]) -> None:
    for part in parts:
        if isinstance(part, ToolPart) and part.id in call_ids:
            part.failed = True


def _trimmed(parts: list[MessagePart]) -> list[MessagePart]:
    """Models pad their text with blank lines, and some send nothing but that before a tool."""
    for part in parts:
        if isinstance(part, TextPart):
            part.text = part.text.strip()
    return [part for part in parts if isinstance(part, ToolPart) or part.text]


class ChatAgent:
    """Runs a single chat turn: model routing + optional MCP tool loop, persisting
    via ChatStore. One instance per request."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.store = ChatStore(db)
        self.context = ChatContextBuilder(db)

    async def _open_chat(
        self, user_id: UUID, chat_id: UUID | None, model_id: UUID | None, content: str
    ) -> Chat:
        if chat_id is None:
            if not model_id:
                raise HTTPException(400, "model_id is required to start a new chat")
            return await self.store.new(user_id, model_id, title=_derive_title(content))

        chat = await self.store.load(chat_id, user_id)
        if model_id and model_id != chat.model_id:
            chat.chat_model = await self.store.active_model(model_id)
        elif not chat.chat_model.is_active:
            chat.chat_model = await get_default_chat_model(self.db)
        return chat

    async def run_completion(
        self,
        user_id: UUID,
        *,
        chat_id: UUID | None,
        model_id: UUID | None,
        content: str,
        session_id: UUID | None = None,
        access_token: str | None = None,
    ) -> tuple[Chat, MessageSchema]:
        is_new_chat = chat_id is None

        chat = await self._open_chat(user_id, chat_id, model_id, content)

        system_prompt = await self.context.system_prompt(user_id)
        await self.db.commit()

        _add_message(chat, ChatRole.user, [TextPart(text=content)])
        parts = await self._generate_reply(chat, system_prompt, access_token, session_id)
        reply = _add_message(chat, ChatRole.assistant, _trimmed(parts), chat.chat_model.id)
        chat = await self.store.persist(chat, user_id, invalidate_list=is_new_chat)

        return chat, reply

    async def stream_completion(
        self,
        user_id: UUID,
        *,
        chat_id: UUID | None,
        model_id: UUID | None,
        content: str,
        session_id: UUID | None = None,
        access_token: str | None = None,
    ) -> AsyncIterator[dict]:
        """Same turn as `run_completion`, but yielded as events: a `start`, then
        `token` / `toolCall` / `toolResult` as they happen, then `done` once the
        reply is persisted."""
        is_new_chat = chat_id is None

        chat = await self._open_chat(user_id, chat_id, model_id, content)

        system_prompt = await self.context.system_prompt(user_id)
        await self.db.commit()

        question = _add_message(chat, ChatRole.user, [TextPart(text=content)])

        yield {
            "type": "start",
            "chatId": str(chat.id),
            "title": chat.title,
            "createdAt": question.created_at.isoformat(),
        }

        parts: list[MessagePart] = []
        finished: set[str] = set()
        status = MessageStatus.complete

        async for event in self._stream_reply(chat, system_prompt, access_token, session_id):
            if event["type"] == "token":
                if parts and isinstance(parts[-1], TextPart):
                    parts[-1].text += event["text"]
                else:
                    parts.append(TextPart(text=event["text"]))
            elif event["type"] == "toolCall":
                parts.append(ToolPart(id=event["id"], name=event["name"], args=event["args"]))
            elif event["type"] == "toolResult":
                finished.add(event["id"])
                if event["failed"]:
                    _mark_failed(parts, {event["id"]})
            elif event["type"] == "error":
                status = MessageStatus.failed

            yield event

        if status == MessageStatus.failed:
            tools = (part.id for part in parts if isinstance(part, ToolPart))
            _mark_failed(parts, {id_ for id_ in tools if id_ and id_ not in finished})

        reply = _add_message(chat, ChatRole.assistant, _trimmed(parts), chat.chat_model.id, status)
        chat = await self.store.persist(chat, user_id, invalidate_list=is_new_chat)

        yield {
            "type": "done",
            "chatId": str(chat.id),
            "title": chat.title,
            "parts": [part.model_dump(mode="json") for part in reply.parts],
            "status": reply.status,
            "createdAt": reply.created_at.isoformat(),
        }

    def _run_metadata(
        self, chat: Chat, *, session_id: UUID | None, streamed: bool, history_messages: int
    ) -> AiRunMetadata:
        return AiRunMetadata(
            model=chat.chat_model,
            user_id=chat.user_id,
            purpose=AiUsagePurpose.chat,
            trigger=AiRunTrigger.user,
            session_id=session_id,
            chat_id=chat.id,
            streamed=streamed,
            history_messages=history_messages,
        )

    async def _stream_reply(
        self,
        chat: Chat,
        system_prompt: str,
        access_token: str | None,
        session_id: UUID | None,
    ) -> AsyncIterator[dict]:
        """Stream the reply, preferring the tool loop. If the agent fails before
        emitting anything we fall back to a plain stream; if either fails mid-stream we
        surface an error instead, so the user never sees duplicated text."""
        llm = build_chat_model(chat.chat_model)
        history = _history(chat)
        metadata = self._run_metadata(
            chat, session_id=session_id, streamed=True, history_messages=len(history)
        )
        recorder = usage_recorder(metadata)
        config = ai_run_config(metadata, recorder)

        try:
            if access_token:
                emitted = False
                try:
                    async for event in self._stream_agent(
                        llm, config, system_prompt, history, access_token
                    ):
                        emitted = True
                        yield event
                except Exception:
                    logger.exception("MCP agent stream failed (emitted=%s)", emitted)
                    if emitted:
                        yield {"type": "error", "message": CHAT_STOPPED_EARLY}
                        return
                    fallback = metadata.model_copy(update={"agent_failed": True})
                    config = ai_run_config(fallback, recorder)
                else:
                    return

            emitted = False
            try:
                async for event in self._stream_plain(llm, config, system_prompt, history):
                    emitted = True
                    yield event
            except Exception:
                if not emitted:
                    raise
                logger.exception("Plain chat stream failed partway")
                yield {"type": "error", "message": CHAT_STOPPED_EARLY}

        except (asyncio.CancelledError, GeneratorExit):
            if recorder:
                recorder.record_unfinished()
            raise

    async def _stream_agent(
        self,
        llm: "BaseChatModel",
        config: "RunnableConfig",
        system_prompt: str,
        history: list[dict[str, str]],
        access_token: str,
    ) -> AsyncIterator[dict]:
        from langchain.agents import create_agent

        tools = await load_mcp_tools(access_token)
        agent = create_agent(llm, tools, system_prompt=system_prompt)

        async for event in agent.astream_events(
            {"messages": [*history]}, {**config, "run_name": AiRunName.chat}
        ):
            kind = event.get("event")
            if kind == "on_chat_model_stream":
                chunk: AIMessageChunk | None = event["data"].get("chunk")
                text = chunk.text if chunk is not None else ""
                if text:
                    yield {"type": "token", "text": text}
            elif kind == "on_chat_model_end":
                for part in _tool_parts(event["data"]["output"]):
                    yield {
                        "type": "toolCall",
                        "id": part.id,
                        "name": part.name,
                        "args": part.args,
                    }
            elif kind == "on_tool_end":
                output: ToolMessage = event["data"]["output"]
                failed = output.status == "error"
                yield {
                    "type": "toolResult",
                    "id": output.tool_call_id,
                    "name": event["name"],
                    "failed": failed,
                    # The error text names internal hosts.
                    "result": None if failed else output.text,
                }

    async def _stream_plain(
        self,
        llm: "BaseChatModel",
        config: "RunnableConfig",
        system_prompt: str,
        history: list[dict[str, str]],
    ) -> AsyncIterator[dict]:
        async for chunk in llm.astream(
            [{"role": "system", "content": system_prompt}, *history],
            {**config, "run_name": AiRunName.chat_plain},
        ):
            text = chunk.text
            if text:
                yield {"type": "token", "text": text}

    async def _generate_reply(
        self,
        chat: Chat,
        system_prompt: str,
        access_token: str | None,
        session_id: UUID | None,
    ) -> list[MessagePart]:
        """Reply to the chat's current history. With a bearer this runs the MCP loop;
        without one (or on any MCP failure) it falls back to plain completion."""
        llm = build_chat_model(chat.chat_model)
        history = _history(chat)
        metadata = self._run_metadata(
            chat, session_id=session_id, streamed=False, history_messages=len(history)
        )
        config = ai_run_config(metadata)

        if access_token:
            try:
                return await self._run_agent(llm, config, system_prompt, history, access_token)
            except Exception:
                logger.exception("MCP agent loop failed; falling back to plain completion")
                config = ai_run_config(metadata.model_copy(update={"agent_failed": True}))

        response = await llm.ainvoke(
            [{"role": "system", "content": system_prompt}, *history],
            {**config, "run_name": AiRunName.chat_plain},
        )
        return [TextPart(text=response.text)]

    async def _run_agent(
        self,
        llm: "BaseChatModel",
        config: "RunnableConfig",
        system_prompt: str,
        history: list[dict[str, str]],
        access_token: str,
    ) -> list[MessagePart]:
        """Run the MCP tool loop over the (cached) tools for this bearer, which the
        MCP server executes as that user (per-user isolation)."""
        from langchain.agents import create_agent
        from langchain_core.messages import AIMessage, ToolMessage

        tools = await load_mcp_tools(access_token)
        agent = create_agent(llm, tools, system_prompt=system_prompt)
        result = await agent.ainvoke(
            {"messages": [*history]}, {**config, "run_name": AiRunName.chat}
        )

        parts: list[MessagePart] = []
        failed: set[str] = set()
        for message in result["messages"][len(history) :]:
            if isinstance(message, AIMessage):
                parts += [TextPart(text=message.text), *_tool_parts(message)]
            elif isinstance(message, ToolMessage) and message.status == "error":
                failed.add(message.tool_call_id)
        _mark_failed(parts, failed)
        return parts
