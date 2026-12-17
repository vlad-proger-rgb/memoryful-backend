from typing import Any
from uuid import UUID

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models._mixins import IDMixin, SoftDeleteMixin, TimestampWithUpdateMixin


class Chat(Base, IDMixin, TimestampWithUpdateMixin, SoftDeleteMixin):
    __tablename__ = "chats"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    model_id: Mapped[UUID] = mapped_column(ForeignKey("chat_models.id"))
    title: Mapped[str]
    legacy_messages: Mapped[list[dict[str, Any]] | None] = mapped_column(
        "messages", JSON, deferred=True
    )

    user: Mapped["User"] = relationship(back_populates="chats")
    chat_model: Mapped["ChatModel"] = relationship(back_populates="chats")
    messages: Mapped[list["ChatMessage"]] = relationship(
        primaryjoin="and_(Chat.id == foreign(ChatMessage.chat_id), "
        "Chat.user_id == foreign(ChatMessage.user_id))",
        order_by="ChatMessage.position",
    )


from .chat_message import ChatMessage
from .chat_model import ChatModel
from .user import User
