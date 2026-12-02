"""Closed publication primitive; no route or transport is registered here."""

import hashlib

from app.services.workspace_access import can_access_workspace, permitted_teaching_document
import re
from typing import Any, Callable, cast

from sqlalchemy.orm import Session

from app.db.models import (
    Conversation,
    Document,
    DocumentChunk,
    Message,
    ProtectedAttempt,
    ResearchWorkspace,
    User,
)
from app.common.chat_modes import MEMBER_CHAT_MODE
from app.services.request_boundary_foundation import BoundaryError, validate_message_dependency, hash_chunk_location, lock_boundary_row, hash_boundary_text

MAX_BATCH_BYTES = 65536


def lock_publication_dependencies(
    db: Session, attempt_id: str,
) -> tuple[ProtectedAttempt, User, Conversation, ResearchWorkspace | None]:
    """Validate the full protected attempt in the caller's transaction."""
    initial = (
        db.query(ProtectedAttempt).filter_by(attempt_id=attempt_id).one_or_none()
    )
    if initial is None or initial.state not in {"consumed", "complete"}:
        raise BoundaryError("attempt_unavailable")
    identity = (
        initial.user_id,
        initial.conversation_id,
        initial.workspace_id,
        initial.executor_id,
        initial.process_id,
        initial.started_ns,
        initial.deadline_ns,
        initial.payload_hash,
        initial.state,
        initial.dependencies,
    )
    user = lock_boundary_row(db, User, identity[0])
    conversation = lock_boundary_row(db, Conversation, identity[1])
    deps = identity[-1]
    if not isinstance(deps, dict):
        raise BoundaryError("dependencies_unavailable")
    from app.services.academic_team_evidence import TEAM_EVIDENCE_MODE, eligible_document, chunk_fingerprint
    member_chat = deps.get("mode") == MEMBER_CHAT_MODE
    team_chat = deps.get("mode") == TEAM_EVIDENCE_MODE
    if (
        user is None
        or not user.is_active
        or user.is_guest
        or conversation is None
        or conversation.deleted_at is not None
        or conversation.user_id != user.id
        or user.authorization_revision != deps.get("user_revision")
        or conversation.authorization_revision != deps.get("conversation_revision")
    ):
        raise BoundaryError("access_changed")
    if member_chat or team_chat:
        if (identity[2] is not None or conversation.mode != MEMBER_CHAT_MODE
            or conversation.workspace_id is not None or conversation.source_scope is not None
            or conversation.source_scope_revision != 0 or deps.get("workspace_revision") is not None
            or (member_chat and (deps.get("documents") != [] or deps.get("chunks") != []))
            or (team_chat and (not deps.get("documents") or not deps.get("chunks")))):
            raise BoundaryError("access_changed")
        workspace = None
    else:
        if type(identity[2]) is not int or identity[2] <= 0 or conversation.mode == MEMBER_CHAT_MODE:
            raise BoundaryError("access_changed")
        workspace = lock_boundary_row(db, ResearchWorkspace, identity[2])
        if (conversation.workspace_id != identity[2] or workspace is None or workspace.status != "active"
            or not workspace.collection or workspace.authorization_revision != deps.get("workspace_revision")
            or not can_access_workspace(user, workspace)):
            raise BoundaryError("access_changed")
    documents, messages, chunks = (
        deps.get(key) for key in ("documents", "messages", "chunks")
    )
    if (
        not isinstance(documents, list)
        or not isinstance(messages, list)
        or not isinstance(chunks, list)
        or not messages
        or any(
            not isinstance(item, dict)
            for items in (documents, messages, chunks)
            for item in items
        )
    ):
        raise BoundaryError("dependencies_unavailable")
    documents = cast(list[dict[str, Any]], documents)
    messages = cast(list[dict[str, Any]], messages)
    chunks = cast(list[dict[str, Any]], chunks)
    if any(
        type(item.get("id")) is not int or item["id"] <= 0
        for items in (documents, messages, chunks)
        for item in items
    ) or any(type(item.get("document_id")) is not int for item in chunks):
        raise BoundaryError("dependencies_unavailable")
    if any(
        len({item["id"] for item in items}) != len(items)
        for items in (documents, messages, chunks)
    ):
        raise BoundaryError("dependencies_unavailable")
    docs = {}
    for item in sorted(documents, key=lambda item: item["id"]):
        doc = lock_boundary_row(db, Document, item["id"])
        if team_chat:
            if doc is None or eligible_document(db, user, doc) != item:
                raise BoundaryError("evidence_changed")
            docs[doc.id] = doc
            continue
        if (
            doc is None
            or workspace is None
            or doc.evidence_mutating
            or doc.status not in {"indexed", "ready"}
            or doc.collection != workspace.collection
            or not doc.source_generation
            or not permitted_teaching_document(db, user, doc)
            or doc.source_generation != item.get("generation")
            or doc.authorization_revision != item.get("revision")
            or not (
                doc.owner_user_id == user.id
                or (doc.visibility == "team" and doc.team_value == user.team_value)
            )
        ):
            raise BoundaryError("evidence_changed")
        docs[doc.id] = doc
    for item in sorted(messages, key=lambda item: item["id"]):
        message = lock_boundary_row(db, Message, item["id"])
        if (member_chat or team_chat) and (message is None or message.endpoint != MEMBER_CHAT_MODE
                           or (message.role == "assistant" and not message.generation_completed)):
            raise BoundaryError("history_unavailable")
        validate_message_dependency(db, message, item, user.id, conversation.id)
    for item in sorted(chunks, key=lambda item: item["id"]):
        chunk = lock_boundary_row(db, DocumentChunk, item["id"])
        if (
            item["document_id"] not in docs
            or chunk is None
            or chunk.document_id != item["document_id"]
            or (team_chat and chunk_fingerprint(chunk) != item)
            or hash_boundary_text(chunk.content) != item.get("sha256")
            or ("location_sha256" in item and hash_chunk_location(chunk.meta) != item["location_sha256"])
        ):
            raise BoundaryError("evidence_changed")
    locked = (
        db.query(ProtectedAttempt)
        .filter_by(attempt_id=attempt_id)
        .with_for_update()
        .populate_existing()
        .one_or_none()
    )
    if (
        locked is None
        or (
            locked.user_id,
            locked.conversation_id,
            locked.workspace_id,
            locked.executor_id,
            locked.process_id,
            locked.started_ns,
            locked.deadline_ns,
            locked.payload_hash,
            locked.state,
            locked.dependencies,
        )
        != identity
    ):
        raise BoundaryError("attempt_unavailable")
    return locked, user, conversation, workspace


def publish_once(
    db: Session,
    attempt_id: str,
    batch_id: str,
    batch: bytes,
    *,
    handoff: Callable[[bytes], object] | None = None,
    persist: Callable[[Session, bytes], object] | None = None,
    validate: Callable[[Session], None] | None = None,
) -> object:
    """Revalidate and either persist in the transaction or hand off once after commit."""
    if (
        db.in_transaction()
        or not isinstance(attempt_id, str)
        or not isinstance(batch_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", attempt_id)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", batch_id)
        or type(batch) is not bytes
        or not 0 < len(batch) <= MAX_BATCH_BYTES
        or (callable(handoff) == callable(persist))
    ):
        raise BoundaryError("invalid_publication")
    try:
        locked, user, conversation, workspace = lock_publication_dependencies(db, attempt_id)
        if validate is not None:
            validate(db)
            if not db.in_transaction():
                raise BoundaryError("publication_transaction_lost")
        key = hashlib.sha256((attempt_id + "\0" + batch_id).encode()).hexdigest()
        db.add(
            ProtectedAttempt(
                attempt_id="p-" + key[:62],
                slot_id="p-" + key[:62],
                user_id=user.id,
                conversation_id=conversation.id,
                workspace_id=workspace.id if workspace is not None else None,
                executor_id=locked.executor_id,
                process_id=locked.process_id,
                started_ns=locked.started_ns,
                deadline_ns=locked.deadline_ns,
                payload_hash=hashlib.sha256(batch).hexdigest(),
                state="publication_claimed",
                dependencies={"parent_attempt_id": attempt_id, "batch_id": batch_id},
            )
        )
        db.flush()
        result = persist(db, batch) if persist is not None else None
        if not db.in_transaction():
            raise BoundaryError("publication_transaction_lost")
        db.flush()
    except Exception:
        db.rollback()
        raise
    try:
        db.commit()
    except Exception:
        raise BoundaryError("commit_unknown") from None
    return handoff(batch) if handoff is not None else result
