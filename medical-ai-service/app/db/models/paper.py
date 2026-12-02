from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.time import utc_now_naive
from app.db.session import Base


class Paper(Base):
    __tablename__ = "papers"
    __table_args__ = (
        CheckConstraint("parse_status IN ('parsing', 'parsed', 'parse_failed')", name="ck_papers_parse_status"),
        CheckConstraint("pre_read_status IN ('pending', 'pre_reading', 'pre_read_done', 'pre_read_failed')", name="ck_papers_pre_read_status"),
        CheckConstraint("user_status IN ('pending', 'pre_read', 'worth_reading', 'reading', 'value_extracted', 'not_relevant', 'archived')", name="ck_papers_user_status"),
        Index("ix_papers_user_updated_at", "user_id", "updated_at"),
        Index("ix_papers_user_status", "user_id", "user_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    focus_direction: Mapped[str | None] = mapped_column(String(100), nullable=True)
    method_profile_override: Mapped[str | None] = mapped_column(String(64), nullable=True)
    method_profile_override_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    parse_status: Mapped[str] = mapped_column(String(32), nullable=False, default="parsing")
    pre_read_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    user_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    user = relationship("User")
    parse = relationship("PaperParse", back_populates="paper", cascade="all, delete-orphan", uselist=False)
    pre_read = relationship("PaperPreRead", back_populates="paper", cascade="all, delete-orphan", uselist=False)
    fragments = relationship("PaperFragment", back_populates="paper", cascade="all, delete-orphan")
    notes = relationship("PaperNote", back_populates="paper", cascade="all, delete-orphan")
    method_analyses = relationship("PaperMethodAnalysis", back_populates="paper", cascade="all, delete-orphan")
    method_translations = relationship("PaperMethodTranslation", back_populates="paper", cascade="all, delete-orphan")
    reading_memories = relationship("PaperReadingMemory", back_populates="paper", cascade="all, delete-orphan")
    follow_ups = relationship("PaperFollowUp", back_populates="paper", cascade="all, delete-orphan")

    @property
    def relevance_level(self) -> str | None:
        if not self.pre_read or not self.pre_read.content:
            return None
        relevance = self.pre_read.content.get("relevance")
        return relevance.get("level") if isinstance(relevance, dict) else None

    @property
    def ai_category(self) -> str | None:
        if not self.pre_read or not self.pre_read.content:
            return None
        category = self.pre_read.content.get("ai_category")
        return category if isinstance(category, str) else None


class PaperParse(Base):
    __tablename__ = "paper_parses"

    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True)
    parser_name: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parsed_text: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=True)
    sections: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    tables: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="parse")


class PaperPreRead(Base):
    __tablename__ = "paper_pre_reads"

    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True)
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    panorama: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    analysis_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="pre_read")


class PaperFragment(Base):
    __tablename__ = "paper_fragments"
    __table_args__ = (
        Index("uq_paper_fragments_paper_source", "paper_id", "source_key", unique=True),
        Index("ix_paper_fragments_paper", "paper_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), nullable=False)
    source_key: Mapped[str] = mapped_column(String(64), nullable=False)
    section_title: Mapped[str] = mapped_column(String(255), nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    original_text: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="fragments")
    draft = relationship("PaperFragmentDraft", back_populates="fragment", cascade="all, delete-orphan", uselist=False)
    notes = relationship("PaperNote", back_populates="fragment")


class PaperFragmentDraft(Base):
    __tablename__ = "paper_fragment_drafts"

    fragment_id: Mapped[int] = mapped_column(ForeignKey("paper_fragments.id", ondelete="CASCADE"), primary_key=True)
    translation: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=True)
    terms: Mapped[list[dict[str, str]] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    fragment = relationship("PaperFragment", back_populates="draft")


class PaperNote(Base):
    __tablename__ = "paper_notes"
    __table_args__ = (Index("ix_paper_notes_user_paper", "user_id", "paper_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    fragment_id: Mapped[int | None] = mapped_column(ForeignKey("paper_fragments.id", ondelete="SET NULL"), nullable=True, index=True)
    method_analysis_id: Mapped[int | None] = mapped_column(ForeignKey("paper_method_analyses.id", ondelete="SET NULL"), nullable=True, index=True)
    content: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="notes")
    fragment = relationship("PaperFragment", back_populates="notes")
    method_analysis = relationship("PaperMethodAnalysis", back_populates="notes")


class PaperMethodAnalysis(Base):
    __tablename__ = "paper_method_analyses"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'running', 'succeeded', 'failed')", name="ck_paper_method_analysis_status"),
        Index("ix_paper_method_analyses_paper_created", "paper_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), nullable=False)
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    template_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    classification_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="method_analyses")
    notes = relationship("PaperNote", back_populates="method_analysis")
    translations = relationship("PaperMethodTranslation", back_populates="method_analysis", cascade="all, delete-orphan")


class PaperMethodTranslation(Base):
    __tablename__ = "paper_method_translations"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'running', 'succeeded', 'failed', 'timed_out')", name="ck_paper_method_translation_status"),
        UniqueConstraint("user_id", "paper_id", "method_analysis_id", "source_kind", "source_key", name="uq_paper_method_translation_source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    method_analysis_id: Mapped[int] = mapped_column(ForeignKey("paper_method_analyses.id", ondelete="CASCADE"), nullable=False, index=True)
    source_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    source_key: Mapped[str] = mapped_column(String(128), nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    translated_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="method_translations")
    method_analysis = relationship("PaperMethodAnalysis", back_populates="translations")


class PaperReadingMemory(Base):
    __tablename__ = "paper_reading_memories"
    __table_args__ = (UniqueConstraint("user_id", "paper_id", name="uq_paper_reading_memory_user_paper"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    last_route: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_anchor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    read_fragment_ids: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="reading_memories")


class PaperFollowUp(Base):
    __tablename__ = "paper_follow_ups"
    __table_args__ = (UniqueConstraint("user_id", "paper_id", "request_fingerprint", name="uq_paper_follow_up_request"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    method_analysis_id: Mapped[int | None] = mapped_column(ForeignKey("paper_method_analyses.id", ondelete="SET NULL"), nullable=True)
    fragment_id: Mapped[int | None] = mapped_column(ForeignKey("paper_fragments.id", ondelete="SET NULL"), nullable=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    contract_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scope: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)

    paper = relationship("Paper", back_populates="follow_ups")

    @property
    def source_boundary(self) -> str | None:
        decision = self.scope.get("decision") if isinstance(self.scope, dict) else None
        return decision.get("source_boundary") if isinstance(decision, dict) else None

    @property
    def answer_kind(self) -> str | None:
        decision = self.scope.get("decision") if isinstance(self.scope, dict) else None
        return decision.get("answer_kind") if isinstance(decision, dict) else None

    @property
    def supporting_span(self) -> str | None:
        decision = self.scope.get("decision") if isinstance(self.scope, dict) else None
        return decision.get("supporting_span") if isinstance(decision, dict) else None
