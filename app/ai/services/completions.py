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
from app.enums import AiRunName, AiRunTrigger, AiUsagePurpose
from app.models import Chat
from app.schemas import MessageSchema, ToolCallSchema

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from langchain_core.runnables import RunnableConfig

logger = logging.getLogger(__name__)

TITLE_MAX_LEN = 60


def _derive_title(content: str) -> str:
    stripped = " ".join(content.strip().split())
    if len(stripped) <= TITLE_MAX_LEN:
        return stripped or "New chat"
    return stripped[:TITLE_MAX_LEN].rstrip() + "..."


def _extract_text(content: object) -> str:
    """Flatten a model reply to plain text. LangChain 1.x (esp. Gemini) can return
    content blocks, not a string; str() on that leaks a repr, so pull text blocks out."""
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)

    return str(content)


def _dump(message: MessageSchema) -> dict:
    """JSON-mode dump for the `chats.messages` JSON column: `created_at` has to go
    in as an ISO string, not a datetime."""
    return message.model_dump(mode="json")


def _tool_args(raw: object) -> dict:
    """Shrink tool input to something small and JSON-safe for the UI."""
    if not isinstance(raw, dict):
        return {}
    args: dict = {}
    for key, value in raw.items():
        if value is None or isinstance(value, (str, int, float, bool)):
            args[key] = value
        else:
            args[key] = str(value)
    return args


def _to_lc_history(messages: list[dict[str, str]]) -> list:
    """Flat {role, content} history -> LangChain messages. No system message: the
    plain path prepends it, the agent path passes system_prompt to create_agent."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    lc_messages: list = []
    for m in messages:
        if m["role"] == "user":
            lc_messages.append(HumanMessage(content=m["content"]))
        elif m["role"] == "assistant":
            lc_messages.append(AIMessage(content=m["content"]))
        elif m["role"] == "system":
            lc_messages.append(SystemMessage(content=m["content"]))
    return lc_messages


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

        user_message = MessageSchema(
            role="user", content=content, created_at=dt.datetime.now(dt.UTC)
        )
        chat.messages = [*chat.messages, _dump(user_message)]

        reply_text, tools = await self._generate_reply(
            chat, system_prompt, access_token, session_id
        )
        assistant_message = MessageSchema(
            role="assistant", content=reply_text, tools=tools, created_at=dt.datetime.now(dt.UTC)
        )

        chat.messages = [*chat.messages, _dump(assistant_message)]
        chat = await self.store.persist(chat, user_id, invalidate_list=is_new_chat)

        return chat, assistant_message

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

        user_created_at = dt.datetime.now(dt.UTC)
        user_message = MessageSchema(role="user", content=content, created_at=user_created_at)
        chat.messages = [*chat.messages, _dump(user_message)]

        yield {
            "type": "start",
            "chatId": str(chat.id),
            "title": chat.title,
            "createdAt": user_created_at.isoformat(),
        }

        # Text is collected per model turn: a turn that ends in a tool call is a
        # preamble ("let me check..."), so segments are joined with a blank line to
        # read the same on reload as it did while streaming.
        segments: list[str] = []
        current: list[str] = []
        tools: list[ToolCallSchema] = []
        async for event in self._stream_reply(chat, system_prompt, access_token, session_id):
            if event["type"] == "token":
                current.append(event["text"])
            elif event["type"] == "toolCall":
                tools.append(ToolCallSchema(name=event["name"], args=event.get("args") or {}))
                if current:
                    segments.append("".join(current))
                    current = []
            yield event

        if current:
            segments.append("".join(current))
        reply_text = "\n\n".join(s.strip() for s in segments if s.strip())

        assistant_created_at = dt.datetime.now(dt.UTC)
        assistant_message = MessageSchema(
            role="assistant",
            content=reply_text,
            tools=tools,
            created_at=assistant_created_at,
        )
        chat.messages = [*chat.messages, _dump(assistant_message)]
        chat = await self.store.persist(chat, user_id, invalidate_list=is_new_chat)

        yield {
            "type": "done",
            "chatId": str(chat.id),
            "title": chat.title,
            "content": reply_text,
            "createdAt": assistant_created_at.isoformat(),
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
        emitting anything we fall back to a plain stream; if it fails mid-stream we
        surface an error instead, so the user never sees duplicated text."""
        llm = build_chat_model(chat.chat_model)
        history = _to_lc_history(chat.messages)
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
                        yield {
                            "type": "error",
                            "message": "The assistant stopped early. Please try again.",
                        }
                        return
                    fallback = metadata.model_copy(update={"agent_failed": True})
                    config = ai_run_config(fallback, recorder)
                else:
                    return

            async for event in self._stream_plain(llm, config, system_prompt, history):
                yield event
        except (asyncio.CancelledError, GeneratorExit):
            if recorder:
                recorder.record_unfinished()
            raise

    async def _stream_agent(
        self,
        llm: "BaseChatModel",
        config: "RunnableConfig",
        system_prompt: str,
        history: list,
        access_token: str,
    ) -> AsyncIterator[dict]:
        from langchain.agents import create_agent

        tools = await load_mcp_tools(access_token)
        agent = create_agent(llm, tools, system_prompt=system_prompt)

        async for event in agent.astream_events(
            {"messages": history}, {**config, "run_name": AiRunName.chat}
        ):
            kind = event.get("event")
            if kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                text = _extract_text(getattr(chunk, "content", "")) if chunk is not None else ""
                if text:
                    yield {"type": "token", "text": text}
            elif kind == "on_tool_start":
                yield {
                    "type": "toolCall",
                    "name": event.get("name", ""),
                    "args": _tool_args(event.get("data", {}).get("input")),
                }
            elif kind == "on_tool_end":
                yield {"type": "toolResult", "name": event.get("name", "")}

    async def _stream_plain(
        self, llm: "BaseChatModel", config: "RunnableConfig", system_prompt: str, history: list
    ) -> AsyncIterator[dict]:
        from langchain_core.messages import SystemMessage

        async for chunk in llm.astream(
            [SystemMessage(content=system_prompt), *history],
            {**config, "run_name": AiRunName.chat_plain},
        ):
            text = _extract_text(chunk.content)
            if text:
                yield {"type": "token", "text": text}

    async def _generate_reply(
        self,
        chat: Chat,
        system_prompt: str,
        access_token: str | None,
        session_id: UUID | None,
    ) -> tuple[str, list[ToolCallSchema]]:
        """Reply to the chat's current history. With a bearer this runs the MCP loop;
        without one (or on any MCP failure) it falls back to plain completion."""
        from langchain_core.messages import SystemMessage

        llm = build_chat_model(chat.chat_model)
        history = _to_lc_history(chat.messages)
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
            [SystemMessage(content=system_prompt), *history],
            {**config, "run_name": AiRunName.chat_plain},
        )
        return _extract_text(response.content), []

    async def _run_agent(
        self,
        llm: "BaseChatModel",
        config: "RunnableConfig",
        system_prompt: str,
        history: list,
        access_token: str,
    ) -> tuple[str, list[ToolCallSchema]]:
        """Run the MCP tool loop over the (cached) tools for this bearer, which the
        MCP server executes as that user (per-user isolation)."""
        from langchain.agents import create_agent
        from langchain_core.messages import AIMessage

        tools = await load_mcp_tools(access_token)
        agent = create_agent(llm, tools, system_prompt=system_prompt)
        result = await agent.ainvoke({"messages": history}, {**config, "run_name": AiRunName.chat})

        replies = [
            m for m in result.get("messages", [])[len(history) :] if isinstance(m, AIMessage)
        ]
        calls = [
            ToolCallSchema(name=call["name"], args=_tool_args(call.get("args")))
            for message in replies
            for call in message.tool_calls
        ]

        # The reply text is the last AIMessage with non-empty content (trailing
        # tool-call AIMessages are empty).
        for message in reversed(replies):
            text = _extract_text(message.content)
            if text:
                return text, calls
        return "", calls
