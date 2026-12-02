"""Durable identities of isolated Vision turns."""
from sqlalchemy import Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class VisionPilotTurn(Base):
    __tablename__ = 'vision_pilot_turns'

    operation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor: Mapped[str] = mapped_column(String(36), nullable=False)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    vision_body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    native_operation_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    local_error: Mapped[str | None] = mapped_column(String(40))
