"""Durable receipt boundaries for the isolated Vision knowledge API."""

from sqlalchemy import JSON, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class VisionKnowledgeTurn(Base):
    __tablename__ = "vision_knowledge_turns"

    operation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False)
    identity_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    request_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    workspace_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    owner_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    native_operation_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    retrieval_run_id: Mapped[str | None] = mapped_column(String(36))
    retrieval_source: Mapped[str | None] = mapped_column(String(24))
    retrieval_status: Mapped[str | None] = mapped_column(String(12))
    provider_admissions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    local_error: Mapped[str | None] = mapped_column(String(40))
