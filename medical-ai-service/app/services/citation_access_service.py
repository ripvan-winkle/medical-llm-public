from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, cast
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.common.chat_modes import MEMBER_CHAT_MODE
from app.services.workspace_access import can_access_workspace
from app.db.models import Conversation, DocumentChunk, Message, ProtectedAttempt, User
from app.services.document_service import get_visible_document

REDACTED_ANSWER = "[回答来源暂无法完整验证，原回答暂不可显示]"


def citation_is_accessible(
    db: Session, user: User, conversation: Conversation, citation: Any
) -> bool:
    if not isinstance(citation, dict):
        return False
    document_id, chunk_index = citation.get("document_id"), citation.get("chunk_index")
    if (
        not isinstance(document_id, int)
        or isinstance(document_id, bool)
        or not isinstance(chunk_index, int)
    ):
        return False
    if conversation.workspace is None or conversation.workspace.status != "active":
        return False
    workspace = conversation.workspace
    if not can_access_workspace(user, workspace):
        return False
    try:
        document = get_visible_document(db, user, document_id)
    except HTTPException:
        return False
    if (
        document.evidence_mutating
        or document.status not in {"indexed", "ready"}
        or document.collection != conversation.workspace.collection
    ):
        return False
    chunk = (
        db.query(DocumentChunk)
        .filter_by(document_id=document.id, chunk_index=chunk_index)
        .one_or_none()
    )
    if chunk is None or not chunk.vector_id:
        return False
    content = citation.get("content")
    snippet = citation.get("snippet")
    if content and (not isinstance(content, str) or content != chunk.content):
        return False
    if snippet and (not isinstance(snippet, str) or snippet not in chunk.content):
        return False
    return bool(content or snippet)


def evidence_is_accessible(
    db: Session, user: User, conversation: Conversation, payload: dict[str, Any] | None
) -> bool:
    payload = payload or {}
    citations = payload.get("citations") or []
    if not isinstance(citations, list):
        return False
    if not citations and (
        payload.get("used_knowledge_base")
        or payload.get("evidence_matrix")
        or payload.get("claim_support")
    ):
        return False
    return all(
        citation_is_accessible(db, user, conversation, citation)
        for citation in citations
    )


def safe_message(
    db: Session, user: User, conversation: Conversation, message: Message
) -> tuple[str, dict[str, Any] | None]:
    if message.role == "assistant":
        metadata = message.meta if isinstance(message.meta, dict) else {}
        parent, batch = (
            metadata.get("protected_attempt"),
            metadata.get("protected_batch"),
        )
        if (
            isinstance(parent, str)
            and batch == "answer"
            and isinstance(metadata.get("citations"), list)
        ):
            member_chat = conversation.mode == MEMBER_CHAT_MODE
            team_evidence = (
                metadata.get("answer_mode") == "auto" and metadata.get("used_knowledge_base") is True
                and bool(metadata["citations"])
            )
            if (member_chat or message.endpoint == MEMBER_CHAT_MODE) and (
                not member_chat or message.endpoint != MEMBER_CHAT_MODE
                or not message.generation_completed
                or (not team_evidence and (metadata.get("used_knowledge_base") is not False
                    or metadata.get("citations") != []))
            ):
                return REDACTED_ANSWER, {"citation_status": "unavailable"}
            from sqlalchemy.orm import sessionmaker
            from app.services.request_boundary_publication import publish_once

            published = {"answer": message.content, "citations": metadata["citations"]}
            if "claim_support" in metadata:
                if not isinstance(metadata["claim_support"], list):
                    return REDACTED_ANSWER, {"citation_status": "unavailable"}
                published["claim_support"] = metadata["claim_support"]
            if "answer_structure" in metadata:
                published["answer_structure"] = metadata["answer_structure"]
            payload = json.dumps(
                published,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
            key = (
                "p-" + hashlib.sha256((parent + "\0" + batch).encode()).hexdigest()[:62]
            )
            try:
                with sessionmaker(
                    bind=db.get_bind(), expire_on_commit=False
                )() as session:

                    def recheck(tx, content):
                        if team_evidence:
                            from app.services.academic_team_evidence import TEAM_EVIDENCE_MODE
                            attempt = tx.get(ProtectedAttempt, parent)
                            if attempt is None or attempt.dependencies.get("mode") != TEAM_EVIDENCE_MODE:
                                raise ValueError("protected team message mismatch")
                        stored = (
                            tx.query(Message)
                            .filter_by(
                                id=message.id,
                                conversation_id=conversation.id,
                                role="assistant",
                            )
                            .with_for_update()
                            .one_or_none()
                        )
                        original = (
                            tx.query(ProtectedAttempt)
                            .filter_by(
                                attempt_id=key,
                                state="publication_claimed",
                                user_id=user.id,
                                conversation_id=conversation.id,
                            )
                            .one_or_none()
                        )
                        if (
                            stored is None
                            or stored.content != message.content
                            or stored.meta != metadata
                            or (member_chat and (stored.endpoint != MEMBER_CHAT_MODE or not stored.generation_completed))
                            or ("answer_structure" in metadata and stored.generation_completed
                                != (metadata["answer_structure"]["status"] not in {"invalid_structure", "interrupted"}))
                            or original is None
                            or original.payload_hash
                            != hashlib.sha256(content).hexdigest()
                            or original.dependencies
                            != {"parent_attempt_id": parent, "batch_id": batch}
                        ):
                            raise ValueError("protected message mismatch")
                        return stored.content, stored.meta

                    result = publish_once(
                        session,
                        parent,
                        "read-" + uuid.uuid4().hex,
                        payload,
                        persist=recheck,
                    )
                    return cast(tuple[str, dict[str, Any] | None], result)
            except Exception:
                pass
        return REDACTED_ANSWER, {"citation_status": "unavailable"}
    return message.content, message.meta
