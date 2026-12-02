from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field, StrictInt
from typing import Literal

from app.ai.llm import get_llm
from app.api.deps import get_current_user, get_db
from app.api.protected_boundary import require_protected_boundary, require_protected_rag, require_protected_rag_read
from app.db.models import User
from app.schemas.chat import (
    BulkDeleteResponse,
    ConversationBulkDeleteRequest,
    ConversationRead,
    ConversationAnswerModeRequest,
    ConversationRenameRequest,
    ConversationWorkspaceRequest,
    CitationReadabilityRead,
    CitationReadabilityRequest,
    RAGCitationRead,
    MessageRead,
    WorkspaceRead,
    WorkspaceCreateRequest,
    WorkspaceManagementRead,
    WorkspaceStatusRequest,
)
from app.services.citation_readability_service import translate_citation_snippet
from app.services.chat_service import (
    delete_conversation,
    delete_conversations,
    get_user_conversation,
    list_conversations,
    list_messages,
    rename_conversation,
    archive_conversation,
)
from app.services.workspace_service import bind_workspace_to_conversation, create_owned_workspace, list_visible_workspaces
from app.services.workspace_management import list_managed_workspaces, retire_workspace, set_workspace_status

router = APIRouter()
_review_tasks: set[asyncio.Task] = set()
_review_reservations = 0


class StartReviewRequest(BaseModel):
    operation_id: str = Field(min_length=1, max_length=64)


class StopChatRequest(BaseModel):
    attempt_id: str = Field(min_length=1, max_length=64)


class ConfirmedStudy(BaseModel):
    document_id: StrictInt
    study_type: Literal['human', 'animal', 'other']
    species: Literal['mouse', 'unknown'] | None = None


class SourceScopeRequest(BaseModel):
    document_ids: list[StrictInt] = Field(max_length=10)
    studies: list[ConfirmedStudy] | None = Field(default=None, max_length=10)


@router.patch("/conversations/{conversation_id}/answer-mode", response_model=ConversationRead)
def set_conversation_answer_mode(conversation_id: int, payload: ConversationAnswerModeRequest,
                                 current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.member_chat_operations import change_answer_mode
    return change_answer_mode(db, current_user.id, conversation_id, payload.answer_mode)


@router.get('/conversations/{conversation_id}/source-scope', dependencies=[Depends(require_protected_rag)])
def get_conversation_source_scope(conversation_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.conversation_source_scope import read_scope
    return read_scope(db, current_user.id, conversation_id, allow_invalid=True)


@router.put('/conversations/{conversation_id}/source-scope', dependencies=[Depends(require_protected_rag)])
def set_conversation_source_scope(conversation_id: int, payload: SourceScopeRequest,
                                  current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.conversation_source_scope import write_scope
    studies = [item.model_dump(exclude_none=True) for item in payload.studies] if payload.studies is not None else None
    return write_scope(db, current_user.id, conversation_id, payload.document_ids, studies=studies)


@router.post('/conversations/{conversation_id}/messages/{message_id}/reviews', dependencies=[Depends(require_protected_boundary)])
async def start_message_review(conversation_id: int, message_id: int, payload: StartReviewRequest,
                               request: Request, current_user: User = Depends(get_current_user),
                               db: Session = Depends(get_db)):
    global _review_reservations
    from app.core.config import settings
    from app.services.review_operation_service import run_review_attempt, start_review
    executor = getattr(request.app.state, 'review_executor', None)
    if not callable(executor):
        raise HTTPException(status_code=503, detail='Review executor is not configured')
    if len(_review_tasks) + _review_reservations >= settings.REVIEW_MAX_CONCURRENT:
        from app.services.review_operation_service import get_review
        try:
            return await asyncio.to_thread(get_review, db, current_user.id, conversation_id, message_id, payload.operation_id)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            raise HTTPException(status_code=429, detail='Review capacity is busy') from exc
    _review_reservations += 1
    try:
        result, snapshot, op_id = await asyncio.to_thread(start_review, db, current_user.id, conversation_id, message_id, payload.operation_id)
        if snapshot is not None and op_id is not None:
            task = asyncio.create_task(run_review_attempt(op_id, result['attempt_id'], snapshot, executor, settings.REVIEW_TIMEOUT_SECONDS))
            _review_tasks.add(task)
            task.add_done_callback(_review_tasks.discard)
        return result
    finally:
        _review_reservations -= 1


@router.get('/conversations/{conversation_id}/messages/{message_id}/reviews/{operation_id}', dependencies=[Depends(require_protected_boundary)])
def get_message_review(conversation_id: int, message_id: int, operation_id: str,
                       current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.review_operation_service import get_review
    return get_review(db, current_user.id, conversation_id, message_id, operation_id)


@router.post('/conversations/{conversation_id}/messages/{message_id}/reviews/{operation_id}/stop', dependencies=[Depends(require_protected_boundary)])
def stop_message_review(conversation_id: int, message_id: int, operation_id: str, payload: StopChatRequest,
                        current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.review_operation_service import stop_review
    return stop_review(db, current_user.id, conversation_id, message_id, operation_id, payload.attempt_id)


@router.get('/conversations/{conversation_id}/messages/{message_id}/reviews/{operation_id}/sources/{source_id}', dependencies=[Depends(require_protected_boundary)])
def get_message_review_source(conversation_id: int, message_id: int, operation_id: str, source_id: str,
                              current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.review_operation_service import get_review
    review = get_review(db, current_user.id, conversation_id, message_id, operation_id)
    if review['state'] != 'complete':
        raise HTTPException(status_code=409, detail='Review is not complete')
    source = next((item for item in review['sources'] if item['id'] == source_id), None)
    if source is None:
        raise HTTPException(status_code=404, detail='Review source not found')
    return source


@router.post("/chat-operations/{operation_id}/stop")
async def stop_chat_operation(
    operation_id: str,
    request: StopChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.chat_operation_service import stop_operation
    from app.api.v1.chat_streaming import cancel_local_stream
    from app.services.member_chat_operations import is_member_operation, stop_member
    from app.services.protected_rag_runtime import stop_with_partial, wait_for_stop_handoff
    if is_member_operation(db, current_user.id, operation_id):
        receipt, stopping = stop_member(db, current_user.id, operation_id, request.attempt_id)
        receipt["local_cancelled"] = cancel_local_stream(request.attempt_id) if stopping else False
        return receipt
    handoff_unconfirmed, handoff_failed = await wait_for_stop_handoff(db, current_user, operation_id, request.attempt_id)
    partial_failed = False
    try:
        result = stop_with_partial(db, current_user, operation_id, request.attempt_id)
    except Exception:
        db.rollback()
        result = None
        partial_failed = True
    partial_available = result is not None
    if result is None:
        candidate = ("unconfirmed" if handoff_unconfirmed else "unavailable"
                     if handoff_failed or partial_failed else "unknown")
        result = stop_operation(db, current_user, operation_id, request.attempt_id, partial_state=candidate)
    if result["state"] == "failed":
        result["local_cancelled"] = cancel_local_stream(request.attempt_id)
        result["upstream_unknown"] = True
        result["handoff_unconfirmed"] = handoff_unconfirmed
        result["partial_state"] = "available" if partial_available else result.get("partial_state", "unknown")
    return result


@router.get("/conversations/{conversation_id}/messages/{message_id}/review-snapshot", dependencies=[Depends(require_protected_boundary)])
def get_review_snapshot(conversation_id: int, message_id: int,
                        current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.evidence_binding_service import build_review_snapshot
    result = build_review_snapshot(db, current_user.id, conversation_id, message_id)
    db.commit()
    return result


@router.get("/chat-operations/{operation_id}")
def get_chat_operation_status(
    operation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.chat_operation_service import operation_status
    from app.services.member_chat_operations import is_member_operation, member_status

    if is_member_operation(db, current_user.id, operation_id):
        return member_status(db, current_user.id, operation_id)
    return operation_status(db, current_user, operation_id)


@router.get("/conversations", response_model=list[ConversationRead])
def get_conversations(
    include_archived: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_conversations(db, current_user.id, include_archived=include_archived)


@router.get("/workspaces", response_model=list[WorkspaceRead])
def get_workspaces(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.automatic_retrieval import document_counts
    from app.services.workspace_access import is_teaching_workspace
    workspaces = list_visible_workspaces(db, current_user.id)
    counts = document_counts(db, current_user, workspaces)
    return [WorkspaceRead.model_validate(w).model_copy(update={'document_count': counts.get(w.collection, 0)})
            for w in workspaces if not is_teaching_workspace(w) or counts.get(w.collection)]


@router.get("/workspaces/chat-documents", dependencies=[Depends(require_protected_rag)])
def search_chat_documents(
    q: str = Query(default="", max_length=128),
    before: int | None = Query(default=None, gt=0),
    limit: int = Query(default=25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.automatic_retrieval import find_chat_documents
    if current_user.is_guest or not current_user.is_active:
        raise HTTPException(status_code=403, detail="Member account required")
    return find_chat_documents(db, current_user, q, before, limit)


@router.get("/workspaces/manage", response_model=list[WorkspaceManagementRead])
def get_managed_workspaces(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    return list_managed_workspaces(db, current_user.id)


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceManagementRead)
def patch_workspace_status(
    workspace_id: int, request: WorkspaceStatusRequest,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    return set_workspace_status(db, current_user.id, workspace_id, request.status)


@router.delete("/workspaces/{workspace_id}", status_code=204)
def delete_workspace(
    workspace_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    retire_workspace(db, current_user.id, workspace_id)
    return Response(status_code=204)


@router.post("/workspaces", response_model=WorkspaceRead, status_code=201)
def create_workspace(
    request: WorkspaceCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return create_owned_workspace(db, current_user, request.display_name, public_api=True)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.patch("/conversations/{conversation_id}/workspace", response_model=ConversationRead)
def set_conversation_workspace(
    conversation_id: int,
    request: ConversationWorkspaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        conversation = get_user_conversation(db, current_user.id, conversation_id)
        bind_workspace_to_conversation(db, current_user, conversation, request.workspace_key)
        return conversation
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/conversations/{conversation_id}/rename", response_model=ConversationRead)
def rename_chat_conversation(
    conversation_id: int,
    request: ConversationRenameRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return rename_conversation(db, current_user.id, conversation_id, request.title)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/conversations/{conversation_id}/archive", response_model=ConversationRead)
def archive_chat_conversation(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return archive_conversation(db, current_user.id, conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/conversations/bulk-delete", response_model=BulkDeleteResponse)
def bulk_delete_chat_conversations(
    request: ConversationBulkDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return delete_conversations(db, current_user.id, request.conversation_ids)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_chat_conversation(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        delete_conversation(db, current_user.id, conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageRead])
def get_conversation_messages(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        from app.services.citation_access_service import safe_message
        conversation = get_user_conversation(db, current_user.id, conversation_id)
        rows = list_messages(db, current_user.id, conversation_id)
        result = []
        for row in rows:
            content, metadata = safe_message(db, current_user, conversation, row)
            if (row.role == "assistant" and not row.generation_completed
                and isinstance(metadata, dict) and metadata.get("protected_attempt")
                and metadata.get("answer_structure", {}).get("status") != "invalid_structure"):
                metadata = {
                    "generation_interrupted": True,
                    "used_knowledge_base": metadata.get("used_knowledge_base") is True,
                }
            item = MessageRead.model_validate(row)
            result.append(item.model_copy(update={"content": content, "meta": metadata}))
        return result
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/conversations/{conversation_id}/citations/readability", response_model=CitationReadabilityRead, dependencies=[Depends(require_protected_boundary)])
async def translate_conversation_citation(
    conversation_id: int,
    request: CitationReadabilityRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return await translate_citation_snippet(db, current_user.id, conversation_id, request, llm=get_llm())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/conversations/{conversation_id}/citations/verify", response_model=RAGCitationRead,
             dependencies=[Depends(require_protected_rag_read)])
def verify_conversation_citation(conversation_id: int, request: CitationReadabilityRequest,
                                 current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        from app.services.citation_readability_service import get_protected_citation
        return get_protected_citation(db, current_user, conversation_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
