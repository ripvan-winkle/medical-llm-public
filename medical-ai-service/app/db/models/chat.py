from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.time import utc_now_naive
from app.db.session import Base


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    answer_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    workspace_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("research_workspaces.id"), nullable=True, index=True
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    authorization_revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    source_scope: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    source_scope_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now_naive, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False
    )

    user = relationship("User", back_populates="conversations")
    workspace = relationship("ResearchWorkspace", back_populates="conversations")
    messages = relationship(
        "Message", back_populates="conversation", cascade="all, delete-orphan"
    )

    @property
    def workspace_key(self) -> str | None:
        return self.workspace.key if self.workspace else None

    @property
    def workspace_display_name(self) -> str | None:
        return self.workspace.display_name if self.workspace else None


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("conversations.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    generation_completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    endpoint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    meta: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now_naive, nullable=False
    )

    conversation = relationship("Conversation", back_populates="messages")
