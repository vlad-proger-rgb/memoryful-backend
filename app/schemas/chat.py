import datetime as dt
from typing import Annotated, Literal
from uuid import UUID

from fastapi_camelcase import CamelModel
from pydantic import ConfigDict, Field, computed_field

from app.enums import ChatRole, MessageStatus


class ToolCallSchema(CamelModel):
    """A tool the assistant ran while producing a message."""

    name: str
    args: dict = {}  # noqa: RUF012  # Pydantic copies mutable defaults per instance


class TextPart(CamelModel):
    type: Literal["text"] = "text"
    text: str


class ToolPart(ToolCallSchema):
    type: Literal["tool"] = "tool"
    id: str | None = None
    failed: bool = False


MessagePart = Annotated[TextPart | ToolPart, Field(discriminator="type")]


class MessageSchema(CamelModel):
    model_config = ConfigDict(from_attributes=True)
    role: ChatRole
    parts: list[MessagePart]
    status: MessageStatus = MessageStatus.complete
    created_at: dt.datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def content(self) -> str:
        return "\n\n".join(part.text for part in self.parts if isinstance(part, TextPart))

    @computed_field  # type: ignore[prop-decorator]
    @property
    def tools(self) -> list[ToolCallSchema]:
        return [part for part in self.parts if isinstance(part, ToolPart)]


class ChatUpdate(CamelModel):
    title: str | None = None
    messages: list[MessageSchema] | None = None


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
