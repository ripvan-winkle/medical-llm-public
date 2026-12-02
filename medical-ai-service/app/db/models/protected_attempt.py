from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.time import utc_now_naive
from app.db.session import Base


class ProtectedAttempt(Base):
    __tablename__ = "protected_attempts"

    attempt_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    conversation_id: Mapped[int] = mapped_column(Integer, nullable=False)
    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    slot_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    executor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    process_id: Mapped[str] = mapped_column(String(64), nullable=False)
    started_ns: Mapped[int] = mapped_column(BigInteger, nullable=False)
    deadline_ns: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    dependencies: Mapped[dict] = mapped_column(JSON, nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
