from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator

from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.ai.rag.rag_service import rag_service
from app.ai.rag.rag_composer import ensure_answer_layers, sanitize_inline_citations
from app.ai.rag.claim_support import split_claim_support
from app.api.v1.chat_shared import (
    MEDICAL_CHAT_SYSTEM_PROMPT,
    rag_query_with_context,
    sse_done,
    stream_direct_llm_answer,
    stream_metadata,
    stream_rag_answer,
)
from app.db.models import User
from app.services.chat_service import add_message
from app.services.chat_operation_service import PreparedOperation, finish_operation, prepare_operation, save_partial

_active_streams: dict[str, asyncio.Task[Any]] = {}
_explicit_stops: set[str] = set()


def register_local_chat_task(attempt_id: str) -> None:
    task = asyncio.current_task()
    if task is not None:
        _active_streams[attempt_id] = task


def release_local_chat_task(attempt_id: str) -> None:
    if _active_streams.get(attempt_id) is asyncio.current_task():
        _active_streams.pop(attempt_id, None)
        _explicit_stops.discard(attempt_id)


def local_chat_stop_requested(attempt_id: str) -> bool:
    return attempt_id in _explicit_stops


def cancel_local_stream(attempt_id: str) -> bool:
    task = _active_streams.get(attempt_id)
    if task is None or task.done() or attempt_id in _explicit_stops:
        return False
    _explicit_stops.add(attempt_id)
    task.cancel()
    return True


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _sse_chunk(content: str) -> str:
    return _sse_event({"type": "chunk", "content": content})


def _sse_citation(citation: dict[str, Any]) -> str:
    return _sse_event({"type": "citation", "citation": citation})


_sse_done = sse_done


def _sse_error(code: str, message: str) -> str:
    return _sse_event({"type": "error", "code": code, "message": message})


_stream_metadata = stream_metadata


def _streaming_response(stream: AsyncGenerator[str, None]) -> StreamingResponse:
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _replay_stream(operation: PreparedOperation) -> StreamingResponse:
    result = operation.replay or {}

    async def events() -> AsyncGenerator[str, None]:
        yield _sse_event({"type": "start", "conversation_id": operation.conversation.id,
                          "operation_id": operation.operation.operation_id})
        yield _sse_chunk(str(result.get("response") or ""))
        for citation in result.get("citations") or []:
            yield _sse_citation(citation)
        yield _sse_done(operation.conversation.id, result.get("citations") or [],
                        bool(result.get("used_knowledge_base")), result.get("fallback_reason"),
                        answer=result.get("response"), kg_used=bool(result.get("kg_used")),
                        kg_hits=result.get("kg_hits") or [], kg_citations=result.get("kg_citations") or [],
                        evidence_matrix=result.get("evidence_matrix"), claim_support=result.get("claim_support"),
                        retrieval_summary=result.get("retrieval_summary"), workspace_id=result.get("workspace_id"),
                        workspace_key=result.get("workspace_key"), workspace_display_name=result.get("workspace_display_name"),
                        workspace_source=result.get("workspace_source"))

    return _streaming_response(events())


def _save_assistant_response(
    db: Session,
    conversation_id: int,
    endpoint: str,
    content: str,
    metadata: dict[str, Any] | None = None,
    interrupted: bool = False,
) -> None:
    if content.strip():
        final_content = f"{content}\n\n[生成中断]" if interrupted else content
        add_message(db, conversation_id, "assistant", final_content, endpoint=endpoint, metadata=metadata, generation_completed=not interrupted)


_stream_direct_llm_answer = stream_direct_llm_answer
_stream_rag_answer = stream_rag_answer
_rag_query_with_context = rag_query_with_context


async def _rag_plan_with_context(
    service,
    question: str,
    *,
    conversation_history,
    current_user: User,
    collection: str | None = None, multi_doc_mode: bool = False, metrics_store=None,
):
    return await service.build_query_plan(
        question,
        conversation_history=conversation_history,
        user_id=current_user.id,
        team_value=current_user.team_value,
        role="guest" if getattr(current_user, "is_guest", False) else current_user.role,
        collection=collection,
        multi_doc_mode=multi_doc_mode,
        metrics_store=metrics_store,
    )


@dataclass
class StreamContext:
    full_response: str = ""
    admission_plan: Any | None = None
    publication_user_id: int | None = None
    citations: list[dict[str, Any]] = field(default_factory=list)
    used_knowledge_base: bool = False
    fallback_reason: str | None = None
    kg_used: bool = False
    kg_hits: list[dict[str, Any]] = field(default_factory=list)
    kg_citations: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    done_kwargs: dict[str, Any] = field(default_factory=dict)
    emit_citations: bool = False


def _prepare_rag_stream_context(
    context: StreamContext,
    plan: Any,
    *,
    metadata_extra: dict[str, Any] | None = None,
    done_kwargs: dict[str, Any] | None = None,
) -> None:
    context.citations = plan.citation_dicts()
    context.used_knowledge_base = plan.used_knowledge_base
    context.fallback_reason = plan.fallback_reason
    context.kg_used = getattr(plan, "kg_used", False)
    context.kg_hits = getattr(plan, "kg_hits", [])
    context.kg_citations = getattr(plan, "kg_citations", [])
    matrix = getattr(plan, "evidence_matrix", None)
    matrix_data = matrix.to_dict() if matrix is not None else None
    context.metadata = _stream_metadata(
        context.citations,
        context.used_knowledge_base,
        context.fallback_reason,
        kg_used=context.kg_used,
        kg_hits=context.kg_hits,
        kg_citations=context.kg_citations,
        extra={"evidence_matrix": matrix_data, "retrieval_summary": getattr(plan, "retrieval_summary", None), **(metadata_extra or {})},
    )
    context.done_kwargs = {"evidence_matrix": matrix_data, "retrieval_summary": getattr(plan, "retrieval_summary", None), **(done_kwargs or {})}


def _finalize_rag_stream(context: StreamContext) -> str:
    final_response, claim_support = split_claim_support(context.full_response, context.citations)
    final_response = sanitize_inline_citations(final_response, len(context.citations))
    if context.used_knowledge_base:
        final_response = ensure_answer_layers(final_response, has_knowledge_base=True)
    context.metadata["claim_support"] = claim_support
    context.done_kwargs = {**context.done_kwargs, "answer": final_response, "claim_support": claim_support}
    context.emit_citations = bool(context.citations)
    return final_response


def _stream_chat_endpoint(
    *,
    db: Session,
    conversation_id: int,
    endpoint: str,
    stream_chunks,
    finalize,
    operation: PreparedOperation | None = None,
) -> StreamingResponse:
    async def event_stream() -> AsyncGenerator[str, None]:
        context = StreamContext()
        started_at = time.monotonic()
        response_saved = False
        task = asyncio.current_task()
        if operation and operation.attempt_id and task:
            _active_streams[operation.attempt_id] = task
        try:
            yield _sse_event({"type": "start", "conversation_id": conversation_id, "operation_id": operation.operation.operation_id if operation else None, "attempt_id": operation.attempt_id if operation else None})
            async for chunk in stream_chunks(context):
                context.full_response += chunk
                if operation and not save_partial(db, operation.operation, operation.attempt_id, context.full_response, context.metadata):
                    raise RuntimeError("Operation has been superseded")
                yield _sse_chunk(chunk)

            if not context.full_response.strip():
                raise RuntimeError("Empty model response")
            final_response = finalize(context)
            if context.publication_user_id is not None and context.citations:
                lease = getattr(context.admission_plan, "admission_lease", None)
                if lease is not None:
                    from app.services.evidence_admission_service import validate_publication
                    await asyncio.to_thread(validate_publication, context.publication_user_id, conversation_id, context.citations)
                elif getattr(context.admission_plan, "admission_signature", None):
                    raise RuntimeError("Protected plan has no model admission")
            context.done_kwargs.setdefault("answer", final_response)
            context.metadata["duration"] = round(time.monotonic() - started_at, 1)
            if operation:
                result = {"response": final_response, "conversation_id": conversation_id,
                          "citations": context.citations, "used_knowledge_base": context.used_knowledge_base,
                          "fallback_reason": context.fallback_reason, "kg_used": context.kg_used,
                          "kg_hits": context.kg_hits, "kg_citations": context.kg_citations,
                          **context.done_kwargs}
                result.pop("answer", None)
                if not finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint=endpoint, content=final_response,
                                        metadata=context.metadata, result=result):
                    raise RuntimeError("Operation has been superseded")
            else:
                _save_assistant_response(db, conversation_id, endpoint, final_response, context.metadata)
            response_saved = True
            if context.emit_citations:
                for citation in context.citations:
                    yield _sse_citation(citation)
            yield _sse_done(
                conversation_id,
                context.citations,
                context.used_knowledge_base,
                context.fallback_reason,
                kg_used=context.kg_used,
                kg_hits=context.kg_hits,
                kg_citations=context.kg_citations,
                **context.done_kwargs,
            )
        except asyncio.CancelledError:
            context.metadata["duration"] = round(time.monotonic() - started_at, 1)
            if operation and not response_saved:
                finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint=endpoint, content=context.full_response,
                                 metadata=context.metadata, result=None, interrupted=True)
            elif not response_saved:
                _save_assistant_response(
                db,
                conversation_id,
                endpoint,
                context.full_response,
                context.metadata,
                interrupted=True,
                )
            if not operation or operation.attempt_id not in _explicit_stops:
                raise
        except Exception as exc:
            context.metadata["duration"] = round(time.monotonic() - started_at, 1)
            if operation and not response_saved:
                finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint=endpoint, content=context.full_response,
                                 metadata=context.metadata, result=None, interrupted=True)
            elif not response_saved:
                _save_assistant_response(
                db,
                conversation_id,
                endpoint,
                context.full_response,
                context.metadata,
                interrupted=True,
                )
            from app.services.evidence_admission_service import EvidenceAdmissionError
            if isinstance(exc, EvidenceAdmissionError):
                yield _sse_error("EVIDENCE_UNAVAILABLE", "资料正在变更或不可用，请稍后重试。")
            else:
                yield _sse_error("STREAM_ERROR", "回答生成失败，请检查会话后重试。")
        finally:
            lease = getattr(context.admission_plan, "admission_lease", None)
            if lease is not None:
                await lease.finish_consumer()
            if operation and operation.attempt_id and _active_streams.get(operation.attempt_id) is task:
                _active_streams.pop(operation.attempt_id, None)
                _explicit_stops.discard(operation.attempt_id)

    return _streaming_response(event_stream())


def stream_ai_chat_response(
    *,
    db: Session,
    conversation_id: int,
    question: str,
    history_dicts: list[dict[str, str]],
    stream_direct_llm_answer=_stream_direct_llm_answer,
    operation: PreparedOperation | None = None,
) -> StreamingResponse:
    async def stream_chunks(context: StreamContext) -> AsyncGenerator[str, None]:
        messages = [
            {"role": "system", "content": MEDICAL_CHAT_SYSTEM_PROMPT},
            *history_dicts,
            {"role": "user", "content": question},
        ]
        async for chunk in stream_direct_llm_answer(messages, question):
            yield chunk

    def finalize(context: StreamContext) -> str:
        return context.full_response

    return _stream_chat_endpoint(
        db=db,
        conversation_id=conversation_id,
        endpoint="ai-chat/stream",
        stream_chunks=stream_chunks,
        finalize=finalize,
        operation=operation,
    )


async def run_ai_chat_stream(
    request,
    current_user: User,
    db: Session,
    *,
    stream_direct_llm_answer=_stream_direct_llm_answer,
) -> StreamingResponse:
    conversation = None
    from app.services.chat_service import get_or_create_conversation

    operation = prepare_operation(db, current_user, request, "ai-chat", workspace=False) if request.operation_id else None
    if operation and operation.replay is not None:
        return _replay_stream(operation)
    if operation:
        conversation, history = operation.conversation, operation.history
    else:
        conversation = get_or_create_conversation(db, current_user.id, request.message, request.conversation_id)
        from app.services.guest_access_service import chat_history
        history = chat_history(db, current_user, conversation.id, request.history_dicts())
        add_message(db, conversation.id, "user", request.message, endpoint="ai-chat/stream")
    return stream_ai_chat_response(
        db=db,
        conversation_id=conversation.id,
        question=request.message,
        history_dicts=history,
        stream_direct_llm_answer=stream_direct_llm_answer,
        operation=operation,
    )


def stream_rag_chat_response(
    *,
    db: Session,
    conversation_id: int,
    question: str,
    history_dicts: list[dict[str, str]],
    current_user: User,
    collection: str | None, multi_doc_mode: bool = False, metrics_store=None,
    rag_service_obj=rag_service,
    stream_rag_answer=_stream_rag_answer,
    operation: PreparedOperation | None = None,
) -> StreamingResponse:
    async def stream_chunks(context: StreamContext) -> AsyncGenerator[str, None]:
        plan = await _rag_plan_with_context(
            rag_service_obj,
            question,
            conversation_history=history_dicts,
            current_user=current_user,
            collection=collection,
            multi_doc_mode=multi_doc_mode, metrics_store=metrics_store,
        )
        _prepare_rag_stream_context(context, plan)
        context.admission_plan = plan
        context.publication_user_id = current_user.id
        async for chunk in stream_rag_answer(question, plan, service=rag_service_obj, user_id=current_user.id, collection=collection):
            yield chunk

    return _stream_chat_endpoint(
        db=db,
        conversation_id=conversation_id,
        endpoint="rag-chat/stream",
        stream_chunks=stream_chunks,
        finalize=_finalize_rag_stream,
        operation=operation,
    )


async def run_rag_chat_stream(
    request,
    current_user: User,
    db: Session,
    *,
    rag_service_obj=rag_service,
    stream_rag_answer=_stream_rag_answer, metrics_store=None,
) -> StreamingResponse:
    from app.services.chat_service import get_or_create_conversation

    operation = prepare_operation(db, current_user, request, "rag-chat", workspace=True) if request.operation_id else None
    if operation and operation.replay is not None:
        return _replay_stream(operation)
    if operation:
        conversation, history = operation.conversation, operation.history
        assert operation.workspace is not None
        collection = operation.workspace.workspace.collection
    else:
        conversation = get_or_create_conversation(db, current_user.id, request.message, request.conversation_id)
        from app.services.guest_access_service import chat_history
        from app.services.workspace_service import resolve_workspace_for_conversation
        history = chat_history(db, current_user, conversation.id, request.history_dicts())
        collection = resolve_workspace_for_conversation(
            db, current_user, conversation, workspace_key=request.workspace_key,
        ).workspace.collection
        add_message(db, conversation.id, "user", request.message, endpoint="rag-chat/stream")
    return stream_rag_chat_response(
        db=db,
        conversation_id=conversation.id,
        question=request.message,
        history_dicts=history,
        current_user=current_user,
        collection=collection,
        multi_doc_mode=request.multi_doc_mode, metrics_store=metrics_store,
        rag_service_obj=rag_service_obj,
        stream_rag_answer=stream_rag_answer,
        operation=operation,
    )


async def run_agent_chat_stream(
    request,
    current_user: User,
    db: Session,
    *,
    rag_service_obj=rag_service,
    stream_rag_answer=_stream_rag_answer, metrics_store=None,
) -> StreamingResponse:
    from app.services.chat_service import get_or_create_conversation
    from app.services.workspace_service import resolve_workspace_for_conversation

    operation = prepare_operation(db, current_user, request, "agent-chat", workspace=True) if request.operation_id else None
    if operation and operation.replay is not None:
        return _replay_stream(operation)
    if operation:
        conversation, history = operation.conversation, operation.history
        workspace_resolution = operation.workspace
        assert workspace_resolution is not None
    else:
        conversation = get_or_create_conversation(db, current_user.id, request.message, request.conversation_id)
        workspace_resolution = resolve_workspace_for_conversation(
            db, current_user, conversation, workspace_key=request.workspace_key,
        )
        from app.services.guest_access_service import chat_history
        history = chat_history(db, current_user, conversation.id, request.history_dicts())
        add_message(db, conversation.id, "user", request.message, endpoint="agent-chat/stream")
    async def stream_chunks(context: StreamContext) -> AsyncGenerator[str, None]:
        plan = await _rag_plan_with_context(
            rag_service_obj,
            request.message,
            conversation_history=history,
            current_user=current_user,
            collection=workspace_resolution.workspace.collection,
            multi_doc_mode=request.multi_doc_mode, metrics_store=metrics_store,
        )
        context.admission_plan = plan
        context.publication_user_id = current_user.id
        _prepare_rag_stream_context(
            context,
            plan,
            metadata_extra={"workspace": {
                "id": workspace_resolution.workspace.id,
                "key": workspace_resolution.workspace.key,
                "display_name": workspace_resolution.workspace.display_name,
                "source": workspace_resolution.source,
            }},
            done_kwargs={
            "workspace_id": workspace_resolution.workspace.id,
            "workspace_key": workspace_resolution.workspace.key,
            "workspace_display_name": workspace_resolution.workspace.display_name,
            "workspace_source": workspace_resolution.source,
            },
        )
        async for chunk in stream_rag_answer(request.message, plan, service=rag_service_obj, user_id=current_user.id, collection=workspace_resolution.workspace.collection):
            yield chunk

    return _stream_chat_endpoint(
        db=db,
        conversation_id=conversation.id,
        endpoint="agent-chat/stream",
        stream_chunks=stream_chunks,
        finalize=_finalize_rag_stream,
        operation=operation,
    )
