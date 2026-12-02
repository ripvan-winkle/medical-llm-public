from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.chat_modes import EVIDENCE_CHAT_MODE, MEMBER_CHAT_MODE
from app.common.time import utc_now_naive
from app.db.models import ChatOperation, Conversation, Message, User
from app.schemas.chat import ChatRequest
from app.services.chat_service import build_conversation_title
from app.services.citation_access_service import evidence_is_accessible, safe_message
from app.services.workspace_service import WorkspaceResolution, resolve_workspace_for_conversation
from app.services.worker_identity import NODE_ID, owner_is_dead


@dataclass
class PreparedOperation:
    operation: ChatOperation
    conversation: Conversation
    history: list[dict[str, str]]
    workspace: WorkspaceResolution | None
    replay: dict[str, Any] | None = None
    attempt_id: str | None = None


def _fingerprint(request: ChatRequest, mode: str) -> str:
    payload: dict[str, Any] = {
        "mode": mode, "message": request.message, "conversation_id": request.conversation_id,
        "workspace_key": request.workspace_key, "collection": request.collection,
        "multi_doc_mode": request.multi_doc_mode,
    }
    if request.source_document_ids:
        payload["source_document_ids"] = request.source_document_ids
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def prepare_operation(db: Session, user: User, request: ChatRequest, mode: str, *, workspace: bool, new_only: bool = False) -> PreparedOperation:
    if not request.operation_id:
        raise ValueError("operation_id required")
    if request.source_document_ids and (
        mode != EVIDENCE_CHAT_MODE or not workspace or not request.workspace_key
        or request.conversation_id is not None or request.collection is not None
    ):
        raise HTTPException(status_code=422, detail={
            "code": "INVALID_SOURCE_SCOPE", "message": "首问指定资料需要明确课题及新的资料会话。",
        })
    fingerprint = _fingerprint(request, mode)
    try:
        db.query(User).filter(User.id == user.id).with_for_update().one()
        operation = db.query(ChatOperation).filter_by(user_id=user.id, operation_id=request.operation_id).with_for_update().populate_existing().first()
        if operation is not None:
            if new_only:
                if request.source_document_ids:
                    raise HTTPException(status_code=409, detail={
                        "code": "OPERATION_CONFLICT", "message": "操作已登记，请检查原操作状态。",
                    })
                raise HTTPException(status_code=409, detail="Operation already exists")
            if operation.fingerprint != fingerprint:
                raise HTTPException(status_code=409, detail="Operation ID does not match the original request")
            conversation = db.query(Conversation).filter_by(id=operation.conversation_id, user_id=user.id).one_or_none()
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            if conversation.mode == MEMBER_CHAT_MODE:
                raise HTTPException(status_code=409, detail={"code": "CONVERSATION_MODE_MISMATCH", "message": "请新建资料对话。"})
            resolution = resolve_workspace_for_conversation(db, user, conversation, workspace_key=request.workspace_key, commit=False) if workspace else None
            if operation.state == "complete":
                result = operation.result
                if not isinstance(result, dict):
                    raise HTTPException(status_code=409, detail="Completed operation result is unavailable")
                if not evidence_is_accessible(db, user, conversation, result):
                    raise HTTPException(status_code=410, detail="引用来源已不可访问")
                db.commit()
                return PreparedOperation(operation, conversation, [], resolution, result)
            if operation.state == "running":
                raise HTTPException(status_code=409, detail="Operation is still running or its outcome is unknown")
            if operation.state != "failed":
                raise HTTPException(status_code=409, detail="Operation state is not recoverable")
            history_rows = db.query(Message).filter(Message.conversation_id == conversation.id, Message.id < operation.user_message_id).order_by(Message.created_at, Message.id).all()
            operation.state = "running"
            operation.worker_node, operation.worker_pid, operation.attempt_id = NODE_ID, os.getpid(), uuid.uuid4().hex
            operation.partial_content, operation.partial_metadata = None, None
            attempt = operation.attempt_id
            db.commit()
            return PreparedOperation(operation, conversation, [{"role": row.role, "content": safe_message(db, user, conversation, row)[0]} for row in history_rows if row.role == "user"], resolution, attempt_id=attempt)

        if request.conversation_id is not None:
            conversation = db.query(Conversation).filter_by(id=request.conversation_id, user_id=user.id).one_or_none()
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            if conversation.mode == MEMBER_CHAT_MODE:
                raise HTTPException(status_code=409, detail={"code": "CONVERSATION_MODE_MISMATCH", "message": "请新建资料对话。"})
        else:
            conversation = Conversation(
                user_id=user.id, title=build_conversation_title(request.message),
                mode=EVIDENCE_CHAT_MODE if mode == EVIDENCE_CHAT_MODE else None,
            )
            db.add(conversation)
            db.flush()
        resolution = resolve_workspace_for_conversation(db, user, conversation, workspace_key=request.workspace_key, commit=False) if workspace else None
        if request.source_document_ids and resolution is not None:
            from app.services.conversation_source_scope import stage_scope

            stage_scope(db, user, conversation, resolution.workspace, request.source_document_ids)
        history_rows = db.query(Message).filter_by(conversation_id=conversation.id).order_by(Message.created_at, Message.id).all()
        history = [{"role": row.role, "content": safe_message(db, user, conversation, row)[0]} for row in history_rows if row.role == "user"]
        scope_meta = ({"source_scope_revision": conversation.source_scope_revision}
                      if mode == "rag-chat" else None)
        message = Message(conversation_id=conversation.id, role="user", content=request.message, endpoint=mode, meta=scope_meta)
        conversation.updated_at = utc_now_naive()
        db.add(message)
        db.flush()
        operation = ChatOperation(user_id=user.id, operation_id=request.operation_id, fingerprint=fingerprint,
                                  state="running", conversation_id=conversation.id, user_message_id=message.id,
                                  worker_node=NODE_ID, worker_pid=os.getpid(), attempt_id=uuid.uuid4().hex,
                                  mode=mode, initial_conversation_id=request.conversation_id,
                                  workspace_key=request.workspace_key, requested_collection=request.collection,
                                  multi_doc_mode=request.multi_doc_mode)
        db.add(operation)
        attempt = operation.attempt_id
        db.commit()
        return PreparedOperation(operation, conversation, history, resolution, attempt_id=attempt)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Operation is already being processed") from exc
    except Exception:
        db.rollback()
        raise


def finish_operation(db: Session, operation: ChatOperation, *, endpoint: str, content: str,
                     metadata: dict[str, Any] | None, result: dict[str, Any] | None,
                     attempt_id: str | None, interrupted: bool = False) -> bool:
    current = (db.query(ChatOperation).filter_by(id=operation.id, state="running", attempt_id=attempt_id)
               .with_for_update().populate_existing().one_or_none())
    if current is None or not attempt_id:
        db.rollback()
        return False
    if content.strip():
        text = f"{content}\n\n[生成中断]" if interrupted else content
        assistant = Message(conversation_id=current.conversation_id, role="assistant", content=text,
                            endpoint=endpoint, meta=metadata, generation_completed=not interrupted)
        db.add(assistant)
        if not interrupted:
            db.flush()
            current.assistant_message_id = assistant.id
    current.state = "failed" if interrupted else "complete"
    current.result = None if interrupted else result
    current.partial_content, current.partial_metadata = None, None
    conversation = db.get(Conversation, current.conversation_id)
    if conversation is not None:
        conversation.updated_at = utc_now_naive()
    db.commit()
    return True


def stop_operation(db: Session, user: User, operation_id: str, attempt_id: str, *, partial_state: str | None = None) -> dict[str, Any]:
    current = (db.query(ChatOperation).filter_by(user_id=user.id, operation_id=operation_id)
               .with_for_update().populate_existing().one_or_none())
    if current is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    conversation = db.query(Conversation).filter_by(id=current.conversation_id, user_id=user.id).one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if current.mode in {"rag-chat", "agent-chat"}:
        resolve_workspace_for_conversation(db, user, conversation, workspace_key=current.workspace_key, commit=False)
    if current.attempt_id != attempt_id:
        raise HTTPException(status_code=409, detail="Attempt has been superseded")
    if current.state == "running":
        current.state = "failed"
        current.result = {"stop_attempt_id": attempt_id, "partial_state": partial_state} if partial_state else None
        current.partial_content, current.partial_metadata = None, None
        conversation.updated_at = utc_now_naive()
    stored = current.result if isinstance(current.result, dict) else {}
    stored_state = stored.get("partial_state") if stored.get("stop_attempt_id") == attempt_id else None
    assistant_id = current.assistant_message_id
    result = {"state": current.state, "conversation_id": conversation.id, "attempt_id": attempt_id}
    db.commit()
    if stored_state == "available":
        message = db.get(Message, assistant_id) if assistant_id else None
        if message is None or message.generation_completed:
            stored_state = "unavailable"
        else:
            content, metadata = safe_message(db, user, conversation, message)
            if content != message.content or metadata != message.meta:
                stored_state = "unavailable"
    if stored_state in {"available", "unconfirmed", "unavailable", "unknown"}:
        result["partial_state"] = stored_state
    return result


def save_partial(db: Session, operation: ChatOperation, attempt_id: str | None, content: str, metadata: dict[str, Any]) -> bool:
    current = (db.query(ChatOperation).filter_by(id=operation.id, state="running", attempt_id=attempt_id)
               .with_for_update().populate_existing().one_or_none())
    if current is None or not attempt_id:
        db.rollback()
        return False
    current.partial_content, current.partial_metadata = content, metadata
    db.commit()
    return True


def operation_status(db: Session, user: User, operation_id: str) -> dict[str, Any]:
    operation = (db.query(ChatOperation).filter_by(user_id=user.id, operation_id=operation_id)
                 .with_for_update().populate_existing().one_or_none())
    if operation is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    conversation = db.query(Conversation).filter_by(id=operation.conversation_id, user_id=user.id).one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if operation.mode in {"rag-chat", "agent-chat"}:
        resolve_workspace_for_conversation(db, user, conversation, workspace_key=operation.workspace_key, commit=False)
    if operation.state == "running" and owner_is_dead(operation.worker_node, operation.worker_pid):
        if operation.mode == "rag-chat":
            operation.state = "unknown"
            operation.result = {"stop_attempt_id": operation.attempt_id, "partial_state": "unknown"}
        else:
            operation.state, operation.attempt_id = "failed", None
        operation.partial_content, operation.partial_metadata = None, None
    message = db.get(Message, operation.user_message_id)
    if message is None:
        raise HTTPException(status_code=410, detail="Operation message is unavailable")
    result = {"operation_id": operation.operation_id, "state": operation.state,
              "conversation_id": conversation.id, "initial_conversation_id": operation.initial_conversation_id,
              "message": message.content, "mode": operation.mode, "workspace_key": operation.workspace_key,
              "collection": operation.requested_collection, "multi_doc_mode": operation.multi_doc_mode,
              "recoverable": bool(operation.mode and operation.state in {"failed", "complete"})}
    if operation.mode == "rag-chat" and operation.assistant_message_id and operation.state in {"complete", "failed"}:
        assistant = db.get(Message, operation.assistant_message_id)
        if assistant is not None and assistant.conversation_id == conversation.id:
            structure = (assistant.meta or {}).get("answer_structure")
            if (isinstance(structure, dict) and structure.get("version") == 2
                and isinstance(structure.get("processing"), dict)):
                db.commit()
                _, metadata = safe_message(db, user, conversation, assistant)
                if metadata == assistant.meta:
                    result["study_processing"] = structure["processing"]
                return result
    if operation.mode == "rag-chat" and not operation.assistant_message_id and operation.state in {"failed", "unknown"}:
        processing = (operation.result or {}).get("study_processing")
        if processing is not None:
            result["study_processing"] = processing
    db.commit()
    return result
