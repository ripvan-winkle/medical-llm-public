"""Persistence and receipts for protected, workspace-free member chat."""

import os
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.common.chat_modes import MEMBER_CHAT_MODE
from app.common.time import utc_now_naive
from app.core.config import settings
from app.services.permission_service import ROLE_USER, TEAM_ACADEMIC_RESEARCH
from app.db.models import ChatOperation, Conversation, Message, ProtectedAttempt, User
from app.schemas.chat import MemberChatRequest
from app.services.chat_service import build_conversation_title
from app.services.request_boundary_foundation import hash_boundary_text, lock_boundary_row
from app.services.worker_identity import NODE_ID, owner_is_dead

RECOVERABLE_CODES = {"MODEL_UNAVAILABLE", "STOPPED"}
ERRORS = {
    "ACCESS_CHANGED": (403, "访问权限已变化。"),
    "NOT_FOUND": (404, "会话或操作不存在。"),
    "CONVERSATION_MODE_MISMATCH": (409, "请新建普通对话后再发送。"),
    "ANSWER_MODE_CHANGED": (409, "回答方式已变化，请重新确认后发送。"),
    "OPERATION_CONFLICT": (409, "该操作已登记或正在处理中，请检查原操作状态。"),
    "MODEL_UNAVAILABLE": (503, "普通问答模型暂不可用。"),
    "AUTHORIZATION_UNAVAILABLE": (503, "暂无法确认普通问答授权，请稍后检查。"),
    "PROVIDER_OUTCOME_UNKNOWN": (503, "上游结果未知，请检查原操作状态。"),
    "ANSWER_TOO_LONG": (422, "回答达到长度上限，未保存完整答复。可缩小问题范围再发送。"),
    "STOPPED": (409, "本轮已停止。"),
}


def member_error(code: str) -> HTTPException:
    status, message = ERRORS[code]
    return HTTPException(status, detail={"code": code, "message": message})


@dataclass(frozen=True)
class MemberContext:
    factory: sessionmaker[Session]
    operation_pk: int
    attempt_id: str
    user_id: int
    conversation_id: int
    message_id: int
    question: str
    answer_mode: Literal["auto", "ordinary"] = "ordinary"


def member_revisions(user: User, conversation: Conversation) -> dict[str, int]:
    return {
        "user_revision": user.authorization_revision,
        "conversation_revision": conversation.authorization_revision,
    }


def lock_member(
    db: Session, user_id: int, conversation_id: int
) -> tuple[User, Conversation]:
    user = lock_boundary_row(db, User, user_id)
    if user is None or not user.is_active or user.is_guest:
        raise member_error("ACCESS_CHANGED")
    conversation = lock_boundary_row(db, Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id or conversation.deleted_at is not None:
        raise member_error("NOT_FOUND")
    if conversation.mode != MEMBER_CHAT_MODE:
        raise member_error("CONVERSATION_MODE_MISMATCH")
    if (conversation.workspace_id is not None or conversation.source_scope is not None
        or conversation.source_scope_revision != 0):
        raise member_error("ACCESS_CHANGED")
    return user, conversation


def is_academic_member(user: User) -> bool:
    return bool(user.is_active and not user.is_guest and user.role == ROLE_USER
                and user.team_value == TEAM_ACADEMIC_RESEARCH)


def change_answer_mode(db: Session, user_id: int, conversation_id: int, answer_mode: str) -> Conversation:
    user, conversation = lock_member(db, user_id, conversation_id)
    if answer_mode == "auto" and not (settings.ACADEMIC_TEAM_AUTO_CHAT_ENABLED and is_academic_member(user)):
        raise member_error("ACCESS_CHANGED")
    if db.query(ChatOperation.id).filter_by(conversation_id=conversation.id, state="running").first():
        raise member_error("OPERATION_CONFLICT")
    conversation.answer_mode = answer_mode
    db.commit()
    return conversation


def _question(
    db: Session, user: User, conversation: Conversation, operation: ChatOperation
) -> Message:
    message = lock_boundary_row(db, Message, operation.user_message_id)
    if (message is None or message.role != "user" or message.endpoint != MEMBER_CHAT_MODE
        or message.conversation_id != conversation.id
        or not isinstance(message.meta, dict)
        or {key: val for key, val in message.meta.items() if key != "answer_mode"} != member_revisions(user, conversation)
        or message.meta.get("answer_mode", "ordinary") not in {"ordinary", "auto"}):
        raise member_error("ACCESS_CHANGED")
    return message


def lock_member_operation(
    db: Session, context: MemberContext, *, state: str = "running"
) -> tuple[ChatOperation, User, Conversation, Message]:
    user, conversation = lock_member(db, context.user_id, context.conversation_id)
    operation = lock_boundary_row(db, ChatOperation, context.operation_pk)
    if (operation is None or operation.user_id != user.id or operation.conversation_id != conversation.id
        or operation.mode != MEMBER_CHAT_MODE or operation.workspace_key is not None
        or operation.requested_collection is not None or operation.multi_doc_mode
        or operation.attempt_id != context.attempt_id or operation.state != state
        or operation.user_message_id != context.message_id):
        raise member_error("OPERATION_CONFLICT")
    message = _question(db, user, conversation, operation)
    if message.content != context.question or (message.meta or {}).get("answer_mode", "ordinary") != context.answer_mode:
        raise member_error("ACCESS_CHANGED")
    return operation, user, conversation, message


def _recoverable(operation: ChatOperation) -> bool:
    result = operation.result or {}
    return bool(operation.state == "failed" and operation.attempt_id
                and operation.assistant_message_id is None and result.get("code") in RECOVERABLE_CODES)


def record_member_failure(context: MemberContext, code: str) -> None:
    with context.factory() as db:
        operation = lock_boundary_row(db, ChatOperation, context.operation_pk)
        if operation is None or operation.attempt_id != context.attempt_id or operation.state != "running":
            return
        operation.state = "unknown" if code == "PROVIDER_OUTCOME_UNKNOWN" else "failed"
        operation.result = {"code": code}
        db.commit()


def prepare_member(db: Session, user_id: int, request: MemberChatRequest) -> MemberContext:
    try:
        user = lock_boundary_row(db, User, user_id)
        if user is None or not user.is_active or user.is_guest:
            raise member_error("ACCESS_CHANGED")
        existing = (db.query(ChatOperation)
                    .filter_by(user_id=user_id, operation_id=request.operation_id).first())
        if request.retry_attempt_id is not None:
            if existing is None or request.conversation_id != existing.conversation_id:
                raise member_error("OPERATION_CONFLICT")
            user, conversation = lock_member(db, user_id, existing.conversation_id)
            operation = lock_boundary_row(db, ChatOperation, existing.id)
            if (operation is None or operation.mode != MEMBER_CHAT_MODE or not _recoverable(operation)
                or operation.attempt_id != request.retry_attempt_id):
                raise member_error("OPERATION_CONFLICT")
            question = _question(db, user, conversation, operation)
            answer_mode = (question.meta or {}).get("answer_mode", "ordinary")
            if question.content != request.message or (request.answer_mode is not None and request.answer_mode != answer_mode):
                raise member_error("OPERATION_CONFLICT")
        else:
            if existing is not None:
                raise member_error("OPERATION_CONFLICT")
            if request.conversation_id is None:
                conversation = Conversation(
                    user_id=user_id, mode=MEMBER_CHAT_MODE, title=build_conversation_title(request.message),
                    answer_mode=request.answer_mode,
                )
                db.add(conversation)
                db.flush()
            else:
                user, conversation = lock_member(db, user_id, request.conversation_id)
            answer_mode = request.answer_mode or "ordinary"
            if answer_mode == "auto" and not is_academic_member(user):
                raise member_error("ACCESS_CHANGED")
            if request.answer_mode is not None and answer_mode != (conversation.answer_mode or "ordinary"):
                raise member_error("ANSWER_MODE_CHANGED")
            revisions: dict[str, Any] = member_revisions(user, conversation)
            if request.answer_mode is not None:
                revisions["answer_mode"] = answer_mode
            question = Message(
                conversation_id=conversation.id, role="user", endpoint=MEMBER_CHAT_MODE,
                content=request.message, meta=revisions,
            )
            db.add(question)
            db.flush()
            operation = ChatOperation(
                user_id=user_id, operation_id=request.operation_id, conversation_id=conversation.id,
                user_message_id=question.id, mode=MEMBER_CHAT_MODE, state="running",
                fingerprint=hash_boundary_text(request.model_dump_json()),
                initial_conversation_id=request.conversation_id,
            )
        running = (db.query(ChatOperation.id).filter_by(
            user_id=user_id, conversation_id=conversation.id, mode=MEMBER_CHAT_MODE, state="running"
        ).with_for_update().first())
        if running is not None:
            raise member_error("OPERATION_CONFLICT")
        operation.attempt_id = uuid.uuid4().hex
        operation.worker_node = NODE_ID
        operation.worker_pid = os.getpid()
        operation.state = "running"
        operation.result = None
        conversation.updated_at = utc_now_naive()
        db.add(operation)
        db.flush()
        context = MemberContext(
            sessionmaker(bind=db.get_bind(), expire_on_commit=False), operation.id,
            operation.attempt_id, user_id, conversation.id, question.id, question.content, answer_mode,
        )
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            try:
                record_member_failure(context, "PROVIDER_OUTCOME_UNKNOWN")
            except Exception:
                pass
            raise member_error("PROVIDER_OUTCOME_UNKNOWN") from exc
        return context
    except IntegrityError as exc:
        db.rollback()
        raise member_error("OPERATION_CONFLICT") from exc
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise member_error("AUTHORIZATION_UNAVAILABLE") from exc


def is_member_operation(db: Session, user_id: int, operation_id: str) -> bool:
    return (db.query(ChatOperation.id)
            .filter_by(user_id=user_id, operation_id=operation_id, mode=MEMBER_CHAT_MODE)
            .first() is not None)


def _lock_receipt(db: Session, user_id: int, operation_id: str) -> tuple[ChatOperation, Message]:
    original = db.query(ChatOperation).filter_by(user_id=user_id, operation_id=operation_id).one_or_none()
    if original is None or original.mode != MEMBER_CHAT_MODE:
        raise member_error("NOT_FOUND")
    user, conversation = lock_member(db, user_id, original.conversation_id)
    operation = lock_boundary_row(db, ChatOperation, original.id)
    if operation is None or operation.mode != MEMBER_CHAT_MODE:
        raise member_error("NOT_FOUND")
    return operation, _question(db, user, conversation, operation)


def _receipt(operation: ChatOperation) -> dict[str, Any]:
    recoverable = _recoverable(operation)
    return {
        "conversation_id": operation.conversation_id,
        "state": operation.state,
        "error_code": (operation.result or {}).get("code"),
        "recoverable": recoverable,
        "retry_attempt_id": operation.attempt_id if recoverable else None,
    }


def member_status(db: Session, user_id: int, operation_id: str) -> dict[str, Any]:
    operation, question = _lock_receipt(db, user_id, operation_id)
    if operation.state == "running" and owner_is_dead(operation.worker_node, operation.worker_pid):
        operation.state = "unknown"
        operation.result = {"code": "PROVIDER_OUTCOME_UNKNOWN"}
    response = {
        **_receipt(operation),
        "operation_id": operation.operation_id,
        "initial_conversation_id": operation.initial_conversation_id,
        "message": question.content,
        "answer_mode": (question.meta or {}).get("answer_mode", "ordinary"),
        "mode": MEMBER_CHAT_MODE,
        "workspace_key": None,
        "collection": None,
        "multi_doc_mode": False,
    }
    db.commit()
    return response


def stop_member(db: Session, user_id: int, operation_id: str, attempt_id: str) -> tuple[dict[str, Any], bool]:
    operation, _ = _lock_receipt(db, user_id, operation_id)
    if operation.attempt_id != attempt_id:
        raise member_error("OPERATION_CONFLICT")
    stopping = operation.state == "running"
    if stopping:
        attempt = db.get(ProtectedAttempt, attempt_id, with_for_update=True)
        may_have_sent = attempt is not None and attempt.state != "claimed"
        operation.state = "unknown" if may_have_sent else "failed"
        operation.result = {"code": "PROVIDER_OUTCOME_UNKNOWN" if may_have_sent else "STOPPED"}
    response = {
        **_receipt(operation), "attempt_id": attempt_id,
        "upstream_unknown": operation.state == "unknown", "partial_state": "unavailable",
    }
    db.commit()
    return response, stopping
