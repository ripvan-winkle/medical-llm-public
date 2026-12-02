from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.time import utc_now_naive
from app.db.session import Base


class ResearchWorkspace(Base):
    __tablename__ = "research_workspaces"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'archived')", name="ck_research_workspaces_status"
        ),
        UniqueConstraint(
            "owner_user_id", "key", name="uq_research_workspaces_owner_key"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    collection: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    is_sample: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), default="active", nullable=False, index=True
    )
    authorization_revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    owner_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now_naive, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False
    )

    owner = relationship("User", foreign_keys=[owner_user_id])
    conversations = relationship("Conversation", back_populates="workspace")
