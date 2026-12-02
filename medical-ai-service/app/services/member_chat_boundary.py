"""Authorize ordinary history and reuse the protected attempt ledger."""

import json
import time
from typing import Any

from sqlalchemy.orm import Session

from app.common.chat_modes import MEMBER_CHAT_MODE
from app.core.config import settings
from app.db.models import ChatOperation, Message, ProtectedAttempt
from app.services.academic_team_evidence import TEAM_EVIDENCE_MODE, TeamHit, bind_team_hits
from app.services.member_chat_operations import MemberContext, lock_member_operation, member_revisions
from app.services.protected_capacity import ProtectedCapacity
from app.services.request_boundary_foundation import (
    BoundaryError, Permit, assistant_dependency, consume_and_invoke, hash_boundary_text, lock_boundary_row,
)
from app.services.request_boundary_publication import lock_publication_dependencies

EXECUTOR = MEMBER_CHAT_MODE
HISTORY_TURNS = 5
MAX_DEPENDENCIES = 4096


def _history(
    db: Session, context: MemberContext, revisions: dict[str, int]
) -> tuple[list[tuple[str, str]], dict[int, dict[str, Any]]]:
    operations = (
        db.query(ChatOperation)
        .filter_by(user_id=context.user_id, conversation_id=context.conversation_id,
                   mode=MEMBER_CHAT_MODE, state="complete")
        .filter(ChatOperation.user_message_id < context.message_id)
        .order_by(ChatOperation.user_message_id.desc())
        .limit(HISTORY_TURNS)
        .all()
    )
    messages: list[tuple[str, str]] = []
    dependencies: dict[int, dict[str, Any]] = {}
    for operation in reversed(operations):
        if not operation.attempt_id or not operation.assistant_message_id:
            continue
        question = lock_boundary_row(db, Message, operation.user_message_id)
        answer = lock_boundary_row(db, Message, operation.assistant_message_id)
        if (question is None or answer is None or question.conversation_id != context.conversation_id
            or answer.conversation_id != context.conversation_id or question.role != "user"
            or answer.role != "assistant" or question.endpoint != MEMBER_CHAT_MODE
            or not isinstance(question.meta, dict)
            or {key: val for key, val in question.meta.items() if key != "answer_mode"} != revisions
            or answer.endpoint != MEMBER_CHAT_MODE or not answer.generation_completed):
            continue
        metadata = answer.meta
        if (not isinstance(metadata, dict) or metadata.get("protected_attempt") != operation.attempt_id
            or metadata.get("used_knowledge_base") is not False or metadata.get("citations") != []):
            continue
        try:
            entry, inherited = assistant_dependency(db, answer, context.user_id, context.conversation_id)
            if (inherited.get("mode") != MEMBER_CHAT_MODE
                or any(inherited.get(key) != value for key, value in revisions.items())):
                continue
            lock_publication_dependencies(db, operation.attempt_id)
        except BoundaryError:
            continue
        question_dependency = {"id": question.id, "sha256": hash_boundary_text(question.content)}
        if question_dependency not in inherited["messages"]:
            continue
        dependencies.update({item["id"]: item for item in inherited["messages"]})
        dependencies[answer.id] = entry
        messages.extend((("user", question.content), ("assistant", answer.content)))
    return messages, dependencies


def claim_member(context: MemberContext, pool: ProtectedCapacity, slot: str) -> Permit:
    permit, _ = claim_member_turn(context, pool, slot, [])
    return permit


def claim_member_turn(
    context: MemberContext, pool: ProtectedCapacity, slot: str, hits: list[TeamHit],
) -> tuple[Permit, list[dict[str, Any]]]:
    with context.factory() as db:
        _, user, conversation, question = lock_member_operation(db, context)
        revisions = member_revisions(user, conversation)
        history, dependencies = _history(db, context, revisions)
        documents, evidence, citations = bind_team_hits(db, user, hits)
        passages = tuple(item["content"] for item in citations)
        dependency_mode = TEAM_EVIDENCE_MODE if citations else MEMBER_CHAT_MODE
        dependencies[question.id] = {"id": question.id, "sha256": hash_boundary_text(question.content)}
        history.append(("user", question.content))
        roles, messages = zip(*history, strict=True)
        if len(dependencies) > MAX_DEPENDENCIES or not pool.owns(slot):
            raise BoundaryError("authorization_unavailable")
        payload_hash = hash_boundary_text(json.dumps(
            {"messages": messages, "chunks": passages, "roles": roles}, ensure_ascii=False, sort_keys=True
        ))
        started = time.monotonic_ns()
        deadline = started + int(settings.PROTECTED_RAG_CLAIM_DELAY_SECONDS * 1_000_000_000)
        db.add(ProtectedAttempt(
            attempt_id=context.attempt_id, user_id=user.id, conversation_id=conversation.id,
            workspace_id=None, slot_id=slot, state="claimed", executor_id=EXECUTOR,
            process_id=pool.process_id, started_ns=started, deadline_ns=deadline, payload_hash=payload_hash,
            dependencies={**revisions, "mode": dependency_mode, "workspace_revision": None,
                          "documents": documents, "chunks": evidence, "messages": list(dependencies.values())},
        ))
        try:
            db.commit()
        except Exception as exc:
            raise BoundaryError("commit_unknown") from exc
    permit = Permit(
        context.attempt_id, slot, messages, passages, payload_hash, EXECUTOR, pool.process_id, started, deadline, roles,
    )
    with context.factory() as db:
        def owns_operation(candidate_slot: str) -> bool:
            lock_member_operation(db, context)
            return pool.owns(candidate_slot)

        consume_and_invoke(
            db, permit, executor_id=EXECUTOR, process_id=pool.process_id, monotonic_ns=time.monotonic_ns,
            slot_owned=owns_operation, invoke=lambda _: None,
        )
    return permit, citations


def verify_member_start(context: MemberContext, permit: Permit) -> None:
    with context.factory() as db:
        lock_publication_dependencies(db, permit.attempt_id)
        lock_member_operation(db, context)
