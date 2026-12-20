from typing import Any
from uuid import UUID

from sqlalchemy import JSON, BigInteger, Enum, ForeignKey, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.enums import ChatRole, MessageStatus
from app.models._mixins import IDMixin, TimestampMixin


class ChatMessage(Base, IDMixin, TimestampMixin):
    __tablename__ = "chat_messages"

    chat_id: Mapped[UUID] = mapped_column(ForeignKey("chats.id"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    model_id: Mapped[UUID | None] = mapped_column(ForeignKey("chat_models.id"))
    position: Mapped[int] = mapped_column(BigInteger, Identity())
    role: Mapped[ChatRole] = mapped_column(Enum(ChatRole, native_enum=False, length=32))
    parts: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    status: Mapped[MessageStatus] = mapped_column(
        Enum(MessageStatus, native_enum=False, length=32),
        default=MessageStatus.complete,
        server_default=MessageStatus.complete,
    )

    __table_args__ = (Index("ix_chat_messages_chat_id_position", "chat_id", "position"),)
