from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.time import utc_now_naive
from app.db.session import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'admin', 'super_admin')", name="ck_users_role"
        ),
        CheckConstraint(
            "team_value IN ('medical_affairs', 'academic_research')",
            name="ck_users_team_value",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        String(32), default="user", nullable=False, index=True
    )
    team_value: Mapped[str] = mapped_column(
        String(64), default="academic_research", nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    authorization_revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    is_guest: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    guest_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    guest_generations: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now_naive, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False
    )

    documents = relationship(
        "Document",
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="Document.user_id",
    )
    conversations = relationship(
        "Conversation", back_populates="user", cascade="all, delete-orphan"
    )
