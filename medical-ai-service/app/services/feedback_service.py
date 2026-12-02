from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Query, Session

from app.db.models import MessageFeedback, User
from app.repositories import FeedbackRepository
from app.schemas.feedback import FeedbackCreate
from app.services.permission_service import ROLE_ADMIN, ROLE_SUPER_ADMIN, trim_citation_metadata


def require_feedback_admin(user: User) -> None:
    if user.role not in {ROLE_ADMIN, ROLE_SUPER_ADMIN}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")


def _sanitize_citation(citation: dict[str, Any]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    if "content" in citation:
        sanitized["content"] = citation["content"]
    if "text" in citation:
        sanitized["text"] = citation["text"]
    for key in ("filename", "document_id", "chunk_index", "score", "rerank_score"):
        if key in citation:
            sanitized[key] = citation[key]
    sanitized["metadata"] = trim_citation_metadata(citation.get("metadata"))
    return sanitized


def _sanitize_citations(citations: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if citations is None:
        return None
    return [_sanitize_citation(citation) for citation in citations]


def create_feedback(db: Session, user: User, data: FeedbackCreate) -> MessageFeedback:
    repository = FeedbackRepository(db)
    feedback = MessageFeedback(
        user_id=user.id,
        team_value=user.team_value,
        conversation_id=data.conversation_id,
        message_id=data.message_id,
        feedback_type=data.feedback_type,
        question=data.question,
        answer=data.answer,
        citations=_sanitize_citations(data.citations),
        chat_mode=data.chat_mode,
    )
    return repository.create_feedback(feedback)


def _scoped_feedback_query(
    db: Session,
    user: User,
    feedback_type: str | None = None,
    team: str | None = None,
) -> Query:
    require_feedback_admin(user)
    repository = FeedbackRepository(db)
    return repository.build_scoped_query(user, feedback_type=feedback_type, team=team)


def list_feedbacks(
    db: Session,
    user: User,
    feedback_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[MessageFeedback]]:
    query = _scoped_feedback_query(db, user, feedback_type=feedback_type)
    total = query.count()
    items = (
        query.order_by(MessageFeedback.created_at.desc(), MessageFeedback.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return total, items


def _citation_contexts(citations: list[dict[str, Any]] | None) -> list[str]:
    contexts: list[str] = []
    for citation in citations or []:
        content = citation.get("content") or citation.get("text")
        if content:
            contexts.append(str(content))
    return contexts


def export_bad_cases(
    db: Session,
    user: User,
    feedback_type: str = "negative",
    team: str | None = None,
) -> Iterator[str]:
    query = _scoped_feedback_query(db, user, feedback_type=feedback_type, team=team)
    for feedback in query.order_by(MessageFeedback.created_at.asc(), MessageFeedback.id.asc()).all():
        yield json.dumps(
            {
                "question": feedback.question,
                "answer": feedback.answer,
                "contexts": _citation_contexts(feedback.citations),
                "ground_truth": "",
            },
            ensure_ascii=False,
        ) + "\n"
