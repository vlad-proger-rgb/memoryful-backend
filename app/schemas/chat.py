import datetime as dt
from typing import Annotated, Literal
from uuid import UUID

from fastapi_camelcase import CamelModel
from pydantic import ConfigDict, Field

from app.enums import ChatRole, MessageStatus


class TextPart(CamelModel):
    type: Literal["text"] = "text"
    text: str


class ToolPart(CamelModel):
    type: Literal["tool"] = "tool"
    id: str | None = None
    name: str
    args: dict = {}  # noqa: RUF012  # Pydantic copies mutable defaults per instance
    failed: bool = False


MessagePart = Annotated[TextPart | ToolPart, Field(discriminator="type")]


class MessageSchema(CamelModel):
    model_config = ConfigDict(from_attributes=True)
    role: ChatRole
    parts: list[MessagePart]
    status: MessageStatus = MessageStatus.complete
    created_at: dt.datetime


class ChatUpdate(CamelModel):
    title: str | None = None


class ChatBase(CamelModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str


class ChatListItem(ChatBase):
    created_at: dt.datetime


class ChatDetail(ChatBase):
    user_id: UUID
    model_id: UUID
    messages: list[MessageSchema]
    created_at: dt.datetime
    updated_at: dt.datetime
    chat_model: "ChatModelInDB"


class CompletionCreate(CamelModel):
    chat_id: UUID | None = None
    model_id: UUID | None = None
    content: str


class CompletionResponse(CamelModel):
    chat_id: UUID
    title: str
    message: MessageSchema


from .chat_model import ChatModelInDB
