"""Protected ordinary-member RAG pipeline, kept disabled until registered."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException
from starlette.responses import Response
from sqlalchemy.orm import Session, sessionmaker

from app.ai.llm.impl.protected_deepseek import ProviderOutcomeUnknown
from app.ai.llm.protected_factory import protected_provider
from app.ai.rag.safety import (
    SafetyLevel,
    build_medical_safety_notice,
    check_keyword_safety,
)
from app.common.workspace_keys import ACADEMIC_TEACHING_COLLECTION
from app.core.config import settings
from app.db.models import ChatOperation, Conversation, Document, DocumentChunk, Message, ProtectedAttempt
from app.schemas.chat import ChatResponse
from app.services.chat_operation_service import prepare_operation
from app.services.protected_capacity import ProtectedCapacity, protected_chat_capacity
from app.services import protected_grounded_answer, protected_study_answer
from app.services.protected_answer import VisibleAnswerStream, finalize_protected_answer
from app.services.protected_rag_candidates import (
    claim_from_candidates,
    local_candidates,
    retrieval_history,
    scoped_local_candidates,
)
from app.services.request_boundary_foundation import (
    BoundaryError,
    RequestedChunk,
    claim_once,
    consume_and_invoke,
)
from app.services.request_boundary_publication import MAX_BATCH_BYTES, publish_once

_MAX_ANSWER_BYTES = 262144
@dataclass
class PendingHandoff:
    done: asyncio.Event
    failed: bool = False


_handoffs: dict[str, PendingHandoff] = {}
_handoff_stops: set[str] = set()


async def wait_for_stop_handoff(db, user, operation_id: str, attempt_id: str) -> tuple[bool, bool]:
    """Prevent later local batches and await a bounded in-progress handoff."""
    operation = db.query(ChatOperation).filter_by(user_id=user.id, operation_id=operation_id,
                                                  attempt_id=attempt_id, state="running").one_or_none()
    eligible = operation is not None
    db.rollback()
    if not eligible or attempt_id not in _handoffs:
        return False, False
    _handoff_stops.add(attempt_id)
    pending = _handoffs.get(attempt_id)
    if pending is None:
        return False, False
    try:
        await asyncio.wait_for(pending.done.wait(), timeout=settings.PROTECTED_RAG_STOP_HANDOFF_WAIT_SECONDS)
        return False, pending.failed
    except TimeoutError:
        return True, False


def _error(code: str) -> HTTPException:
    status = {"ACCESS_CHANGED": 403, "EVIDENCE_CHANGED": 409, "CLARIFICATION_REQUIRED": 409,
              "NO_DOCUMENTS": 404, "NO_MATCH": 404, "INVALID_ANSWER_STRUCTURE": 502}.get(code, 503)
    message = {
        "ACCESS_CHANGED": "访问权限已变化。",
        "EVIDENCE_CHANGED": "资料已变化或不可用。",
        "PROVIDER_OUTCOME_UNKNOWN": "上游结果未知，请检查会话后再决定是否重试。",
        "NO_DOCUMENTS": "当前课题没有可用于问答的资料。",
        "NO_MATCH": "当前课题资料中没有找到相关内容。",
        "INVALID_ANSWER_STRUCTURE": "生成失败，可在会话中查看已授权的原文摘录。",
        "CLARIFICATION_REQUIRED": "请在本会话资料中选择具体研究并确认类型，再继续提问。",
    }.get(code, "受保护问答暂不可用。")
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _mapped(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        if isinstance(exc.detail, dict) and exc.detail.get("code") in {
            "ACCESS_CHANGED",
            "EVIDENCE_CHANGED",
            "AUTHORIZATION_UNAVAILABLE",
            "PROVIDER_OUTCOME_UNKNOWN",
            "NO_DOCUMENTS",
            "NO_MATCH",
            "CLARIFICATION_REQUIRED",
            "INVALID_ANSWER_STRUCTURE",
            "CONVERSATION_MODE_MISMATCH",
            "INVALID_SOURCE_SCOPE",
            "OPERATION_CONFLICT",
        }:
            return exc
        return _error(
            "ACCESS_CHANGED"
            if exc.status_code in {403, 404}
            else "PROVIDER_OUTCOME_UNKNOWN"
            if exc.status_code == 409
            else "AUTHORIZATION_UNAVAILABLE"
        )
    if isinstance(exc, BoundaryError):
        code = str(exc)
        return _error(
            "ACCESS_CHANGED"
            if code == "access_changed"
            else "NO_DOCUMENTS" if code == "no_documents"
            else "NO_MATCH" if code == "no_match"
            else "CLARIFICATION_REQUIRED" if code == "clarification_required"
            else "EVIDENCE_CHANGED"
            if code in {"evidence_changed", "history_unavailable"}
            else "AUTHORIZATION_UNAVAILABLE"
        )
    if isinstance(exc, ProviderOutcomeUnknown):
        return _error("PROVIDER_OUTCOME_UNKNOWN")
    return _error("AUTHORIZATION_UNAVAILABLE")


class IsolatedAnswerProfile(Protocol):
    def instructions(self, request, permit) -> str: ...
    def record_admission(self) -> None: ...
    def render(self, raw, request, permit, question): ...


class RetrievedCandidate(Protocol):
    @property
    def document_id(self) -> int | None: ...

    @property
    def vector_id(self) -> str | None: ...


@dataclass
class RequestContext:
    factory: object
    operation_id: int
    operation_attempt: str
    conversation_id: int
    message_id: int
    workspace_id: int
    collection: str
    user_id: int
    team: str
    role: str
    question: str
    source_scope_revision: int | None = None
    candidate_provider: Callable[..., Awaitable[Sequence[RetrievedCandidate]]] | None = None
    pinned_chunks: tuple[RequestedChunk, ...] | None = None
    authorization_guard: Callable[[], None] | None = None
    publication_guard: Callable[[Session], None] | None = None
    isolated_answer_profile: IsolatedAnswerProfile | None = None
    auto_route: bool = False
    explicit_scope: bool = False
    grounded_answer: bool = False
    grounded_turn: protected_grounded_answer.GroundedTurn | None = None
    selected_scope: bool = False
    retrieval_hits: int | None = None


def prepare(request, user, db) -> RequestContext:
    if user.is_guest or not user.is_active:
        raise _error("ACCESS_CHANGED")
    if request.multi_doc_mode or not request.operation_id:
        raise _error("AUTHORIZATION_UNAVAILABLE")
    try:
        operation = prepare_operation(db, user, request, "rag-chat", workspace=True, new_only=True)
        if (
            operation.replay is not None
            or not operation.attempt_id
            or operation.workspace is None
        ):
            raise _error("AUTHORIZATION_UNAVAILABLE")
        workspace = operation.workspace.workspace
        return RequestContext(
            sessionmaker(bind=db.get_bind(), expire_on_commit=False),
            operation.operation.id,
            operation.attempt_id,
            operation.conversation.id,
            operation.operation.user_message_id,
            workspace.id,
            workspace.collection,
            user.id,
            user.team_value,
            user.role,
            request.message,
            auto_route=not (request.conversation_id or request.workspace_key or request.collection),
            explicit_scope=bool(request.workspace_key or request.source_document_ids),
        )
    except Exception as exc:
        raise _mapped(exc) from None


async def claim(context: RequestContext, service, pool: ProtectedCapacity, slot: str):
    def snapshot_history():
        with context.factory() as db:
            if context.isolated_answer_profile is None:
                from app.services.conversation_source_scope import apply_confirmed_study_scope
                apply_confirmed_study_scope(db, user_id=context.user_id, conversation_id=context.conversation_id,
                    operation_id=context.operation_id, attempt_id=context.operation_attempt,
                    message_id=context.message_id, question=context.question)
            return retrieval_history(db, user_id=context.user_id,
                                     conversation_id=context.conversation_id, message_id=context.message_id)

    retrieval_query, history_snapshot, scope_snapshot, source_scope = await asyncio.to_thread(snapshot_history)
    context.source_scope_revision = source_scope[0]
    if scope_snapshot[3:] != (context.workspace_id, context.collection):
        raise BoundaryError("access_changed")
    from app.services.conversation_source_scope import normalize_scope_expression
    question = normalize_scope_expression(context.question)
    deictic = question.startswith(('它', '其', '该研究')) or '第二项' in question
    restriction = question.startswith(('只讨论', '仅讨论', '只考虑', '仅考虑')) and len(history_snapshot) > 1
    requires_choice = deictic or restriction
    confirmed_studies = bool(source_scope[3] and source_scope[3].get('studies'))
    context.selected_scope = bool(source_scope[1])
    context.grounded_answer = (
        settings.PROTECTED_GROUNDED_ANSWER_ENABLED
        and settings.LLM_PROVIDER.lower() == "qwen"
        and context.isolated_answer_profile is None and not confirmed_studies
        and (context.explicit_scope or context.selected_scope)
    )
    if context.isolated_answer_profile is not None:
        if context.candidate_provider is None or len(history_snapshot) != 1 or source_scope[1]:
            raise BoundaryError('authorization_unavailable')
        candidates = await context.candidate_provider(
            service, context.question, user_id=context.user_id, team_value=context.team,
            role=context.role, collection=context.collection,
        )
    elif ('第二项' in question and not confirmed_studies
        or restriction and not confirmed_studies and not source_scope[1]):
        raise BoundaryError('clarification_required')
    elif len(source_scope[4]) > 1 and requires_choice:
        raise BoundaryError('clarification_required')
    elif source_scope[1]:
        candidates = await scoped_local_candidates(service, retrieval_query, vector_ids=source_scope[2],
            user_id=context.user_id, team_value=context.team, role=context.role, collection=context.collection)
    else:
        if requires_choice:
            raise BoundaryError('clarification_required')
        retrieve = context.candidate_provider or local_candidates
        candidates = await retrieve(service, retrieval_query, user_id=context.user_id,
            team_value=context.team, role=context.role, collection=context.collection)

        if not candidates and context.auto_route and not context.candidate_provider and len(history_snapshot) == 1:
            from app.services.automatic_retrieval import other_scopes, bind_first_hit
            for target in await asyncio.to_thread(other_scopes, context):
                candidates = await retrieve(service, retrieval_query, user_id=context.user_id,
                    team_value=context.team, role=context.role, collection=target[1])
                if candidates:
                    await asyncio.to_thread(bind_first_hit, context, scope_snapshot, target)
                    _, history_snapshot, scope_snapshot, source_scope = await asyncio.to_thread(snapshot_history)
                    break

    context.retrieval_hits = len(candidates)

    def lock_and_claim():
        with context.factory() as db:
            request = claim_from_candidates(
                db,
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                message_id=context.message_id,
                candidates=candidates,
                attempt_id=context.operation_attempt,
                slot_id=slot,
                history_snapshot=history_snapshot,
                scope_snapshot=scope_snapshot,
                source_scope_snapshot=(source_scope[0], source_scope[1], source_scope[3], source_scope[4]),
            )
            if context.pinned_chunks is not None and context.pinned_chunks != request.chunks:
                raise BoundaryError('evidence_changed')
        with context.factory() as db:
            permit = claim_once(
                db,
                request,
                slot_owned=pool.owns,
                executor_id="protected-rag",
                process_id=pool.process_id,
                monotonic_ns=time.monotonic_ns,
                max_claim_delay_ns=int(
                    settings.PROTECTED_RAG_CLAIM_DELAY_SECONDS * 1_000_000_000
                ),
            )
        with context.factory() as db:

            def live_slot(token):
                if not pool.owns(token):
                    return False
                conversation = (db.query(Conversation).filter_by(id=context.conversation_id)
                                .with_for_update().populate_existing().one_or_none())
                if conversation is None or conversation.source_scope_revision != context.source_scope_revision:
                    return False
                operation = (
                    db.query(ChatOperation)
                    .filter_by(
                        id=context.operation_id, attempt_id=context.operation_attempt
                    )
                    .with_for_update()
                    .populate_existing()
                    .one_or_none()
                )
                return operation is not None and operation.state == "running"

            consume_and_invoke(
                db,
                permit,
                executor_id="protected-rag",
                process_id=pool.process_id,
                monotonic_ns=time.monotonic_ns,
                slot_owned=live_slot,
                invoke=lambda _: None,
            )
        return request, permit

    return await asyncio.to_thread(lock_and_claim)


def provider_and_messages(context, pool, slot, permit, service, *, request=None):
    content = "\n\n".join(
        f"[来源{index}] {chunk}" for index, chunk in enumerate(permit.chunks, 1)
    )
    if sum(len(item.encode()) for item in (*permit.messages, *permit.chunks)) > 131072:
        raise BoundaryError("authorization_unavailable")
    schema = None
    if context.grounded_answer:
        if request is None:
            raise BoundaryError("authorization_unavailable")
        context.grounded_turn = protected_grounded_answer.prepare(request, permit, context.question)
        prompt = context.grounded_turn.instructions()
        schema = context.grounded_turn.schema()
    elif request is not None:
        prompt = protected_study_answer.instructions(request, permit)
    else:
        prompt = service.system_prompt.format(context=content) + "\n引用资料时标注对应的 [来源N]；不得编造来源。"
    roles = permit.message_roles or ("user",) * len(permit.messages)
    if context.isolated_answer_profile is not None:
        if request is None or tuple(roles) != ("user",) or tuple(permit.messages) != (context.question,):
            raise BoundaryError("authorization_unavailable")
        prompt = context.isolated_answer_profile.instructions(request, permit)
    messages = [{"role": "system", "content": prompt}]
    messages.extend({"role": role, "content": item} for role, item in zip(roles, permit.messages, strict=True))
    try:
        options = {"response_schema": schema} if schema is not None else {}
        provider = protected_provider(attempt_id=context.operation_attempt, **options)
    except ValueError:
        raise _error("AUTHORIZATION_UNAVAILABLE") from None

    def start_guard():
        if context.authorization_guard is not None:
            context.authorization_guard()
        now = time.monotonic_ns()
        live = pool.owns(slot) and permit.started_ns <= now < permit.deadline_ns
        if live and context.isolated_answer_profile is not None:
            context.isolated_answer_profile.record_admission()
        return live

    return provider, messages, start_guard


def citations(context, request, permit):
    items = []
    with context.factory() as db:
        for selected, content in zip(request.chunks, permit.chunks, strict=True):
            doc, chunk = (
                db.get(Document, selected.document_id),
                db.get(DocumentChunk, selected.chunk_id),
            )
            if doc is None or chunk is None or chunk.document_id != doc.id:
                raise BoundaryError("evidence_changed")
            metadata = chunk.meta if isinstance(chunk.meta, dict) else {}
            start, end = metadata.get("page_start"), metadata.get("page_end")
            if not (type(start) is int and type(end) is int and 0 < start <= end):
                start, end = None, None
            source = (doc.meta or {}).get("academic_teaching") if doc.collection == ACADEMIC_TEACHING_COLLECTION else None
            section = (source or {}).get("publisher_locator") or metadata.get("section_label")
            items.append(
                {
                    "document_id": doc.id,
                    "chunk_index": chunk.chunk_index,
                    "vector_id": chunk.vector_id,
                    "filename": doc.filename,
                    "content": content,
                    "snippet": content[:200],
                    "page_start": start,
                    "page_end": end,
                    "section_label": section if isinstance(section, str) else None,
                    **({"metadata": {"academic_teaching": source}} if source else {}),
                }
            )
    return items


def publish(context, permit, key, content: bytes, *, persist=None):
    def validate(db):
        if context.publication_guard is not None:
            context.publication_guard(db)
        elif context.authorization_guard is not None:
            context.authorization_guard()
        conversation = (db.query(Conversation).filter_by(id=context.conversation_id)
                        .with_for_update().populate_existing().one_or_none())
        if conversation is None or conversation.source_scope_revision != context.source_scope_revision:
            raise BoundaryError("evidence_changed")
        operation = (
            db.query(ChatOperation)
            .filter_by(id=context.operation_id, attempt_id=context.operation_attempt)
            .with_for_update()
            .one_or_none()
        )
        if operation is None or operation.state not in ({"failed"} if key == "structured-error" else {"running", "complete"}):
            raise BoundaryError("access_changed")

    with context.factory() as db:
        return publish_once(
            db,
            permit.attempt_id,
            key,
            content,
            persist=persist,
            handoff=(lambda item: item) if persist is None else None,
            validate=validate,
        )


def save(context, permit, answer: str, refs, claim_support=None, *, structure=None):
    from app.db.models import Message

    data = {"answer": answer, "citations": refs, "claim_support": claim_support or []}
    if structure is not None:
        data["answer_structure"] = structure
    failed = structure is not None and structure["status"] == "invalid_structure"
    payload = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()

    def persist(db, content):
        saved = json.loads(content)
        operation = (
            db.query(ChatOperation)
            .filter_by(
                id=context.operation_id,
                state="running",
                attempt_id=context.operation_attempt,
            )
            .with_for_update()
            .one_or_none()
        )
        if operation is None:
            raise BoundaryError("access_changed")
        result = ChatResponse(
            response=saved["answer"],
            conversation_id=context.conversation_id,
            citations=saved["citations"],
            used_knowledge_base=bool(saved["citations"]),
            claim_support=saved["claim_support"],
            workspace_id=context.workspace_id,
            study_processing=(saved.get("answer_structure") or {}).get("processing"),
        )
        assistant = Message(
                conversation_id=context.conversation_id,
                role="assistant",
                content=saved["answer"],
                endpoint="rag-chat",
                generation_completed=not failed,
                meta={
                    "citations": saved["citations"],
                    "used_knowledge_base": bool(saved["citations"]),
                    "protected_attempt": permit.attempt_id,
                    "protected_batch": "answer",
                    "claim_support": saved["claim_support"],
                    **({"answer_structure": saved["answer_structure"]} if structure is not None else {}),
                },
            )
        db.add(assistant)
        db.flush()
        operation.assistant_message_id = assistant.id
        operation.state = "failed" if failed else "complete"
        operation.result = (
            {"code": "INVALID_ANSWER_STRUCTURE"} if failed else result.model_dump()
        )
        operation.partial_content, operation.partial_metadata = None, None
        return result

    return publish(context, permit, "answer", payload, persist=persist)


def acknowledge_chunk(context, permit, sequence: int, body: bytes, refs, *, structure=None):
    """Record only a chunk whose ASGI send has returned successfully."""
    def persist(db, content):
        operation = (db.query(ChatOperation).filter_by(id=context.operation_id,
                     attempt_id=context.operation_attempt, state="running")
                     .with_for_update().populate_existing().one_or_none())
        proof_id = "p-" + hashlib.sha256(
            (permit.attempt_id + "\0stream-" + str(sequence)).encode()).hexdigest()[:62]
        proof = db.get(ProtectedAttempt, proof_id)
        if (operation is None or proof is None or proof.state != "publication_claimed"
            or proof.payload_hash != hashlib.sha256(content).hexdigest()):
            raise BoundaryError("access_changed")
        event = json.loads(content.removeprefix(b"data: ").strip())
        if (event.get("type") != "chunk" or not isinstance(event.get("content"), str)
            or event.get("answer_structure") != structure):
            raise BoundaryError("invalid_publication")
        metadata = operation.partial_metadata or {}
        if metadata and (metadata.get("protected_attempt") != permit.attempt_id
                         or metadata.get("citations") != refs
                         or metadata.get("answer_structure") != structure
                         or metadata.get("sequence", 0) >= sequence):
            raise BoundaryError("history_unavailable")
        prefix = ""
        if (structure is not None and not operation.partial_content and
                check_keyword_safety(context.question).level in (SafetyLevel.EMERGENCY, SafetyLevel.DANGEROUS)):
            prefix = build_medical_safety_notice(context.question) + "\n\n"
        operation.partial_content = (operation.partial_content or prefix) + event["content"]
        operation.partial_metadata = {"protected_attempt": permit.attempt_id,
                                      "citations": refs, "sequence": sequence,
                                      **({"answer_structure": structure} if structure is not None else {})}

    publish(context, permit, "ack-" + str(sequence), body, persist=persist)


def stop_with_partial(db, user, operation_id: str, attempt_id: str):
    """Atomically stop and persist a revalidated, acknowledged partial answer."""
    operation = db.query(ChatOperation).filter_by(user_id=user.id, operation_id=operation_id).one_or_none()
    if operation is None or operation.mode != "rag-chat" or operation.state != "running" or operation.attempt_id != attempt_id:
        return None
    partial, metadata = operation.partial_content, operation.partial_metadata
    if not partial or not isinstance(metadata, dict) or not isinstance(metadata.get("protected_attempt"), str):
        return None
    parent, refs, op_pk = metadata["protected_attempt"], metadata.get("citations"), operation.id
    if not isinstance(refs, list):
        return None
    answer = partial + "\n\n[生成中断]"
    structure = metadata.get("answer_structure")
    data = {"answer": answer, "citations": refs}
    if structure is not None:
        data["answer_structure"] = {**structure, "status": "interrupted"}
    payload = json.dumps(data, ensure_ascii=False,
                         sort_keys=True, separators=(",", ":")).encode()
    db.rollback()

    def persist(tx, content):
        current = (tx.query(ChatOperation).filter_by(id=op_pk, user_id=user.id,
                   attempt_id=attempt_id, state="running").with_for_update().populate_existing().one_or_none())
        if current is None or current.partial_content != partial or current.partial_metadata != metadata:
            raise BoundaryError("access_changed")
        saved = json.loads(content)
        if structure is not None and tx.get(Conversation, current.conversation_id).source_scope_revision != structure["scope_revision"]:
            raise BoundaryError("evidence_changed")
        message = Message(conversation_id=current.conversation_id, role="assistant",
                          content=saved["answer"], endpoint="rag-chat", generation_completed=False,
                          meta={"citations": saved["citations"], "used_knowledge_base": True,
                                "protected_attempt": parent, "protected_batch": "answer",
                                **({"answer_structure": saved["answer_structure"]} if structure is not None else {})})
        tx.add(message)
        tx.flush()
        current.assistant_message_id = message.id
        current.state = "failed"
        current.result = {"stop_attempt_id": attempt_id, "partial_state": "available"}
        current.partial_content, current.partial_metadata = None, None
        return {"state": "failed", "conversation_id": current.conversation_id, "attempt_id": attempt_id}

    return publish_once(db, parent, "answer", payload, persist=persist)


def render_study(context, raw, request, permit):
    if context.grounded_answer:
        if context.grounded_turn is None:
            raise BoundaryError("authorization_unavailable")
        return protected_grounded_answer.render(
            raw, request, permit, context.question, context.grounded_turn, hits=context.retrieval_hits,
        )
    profile = context.isolated_answer_profile or protected_study_answer
    return profile.render(raw, request, permit, context.question)


def processing_for_error(context, code):
    if not context.grounded_answer or not code or code in {"ACCESS_CHANGED", "EVIDENCE_CHANGED"}:
        return None
    no_evidence = code in {"NO_MATCH", "NO_DOCUMENTS"}
    return protected_grounded_answer.processing(
        "unsupported" if no_evidence else "failed", selected_scope=context.selected_scope,
        hits=context.retrieval_hits if no_evidence else None, bound=0 if no_evidence else None,
    )


async def sync_answer(context: RequestContext, service):
    pool = protected_chat_capacity()
    task = asyncio.current_task()
    provider = None
    from app.api.v1.chat_streaming import _active_streams

    if task is not None:
        _active_streams[context.operation_attempt] = task
    try:
        with pool.acquire() as slot:
            request, permit = await claim(context, service, pool, slot)
            refs = await asyncio.to_thread(citations, context, request, permit)
            structured = settings.LLM_PROVIDER.lower() == "qwen"
            provider, messages, guard = provider_and_messages(
                context, pool, slot, permit, service, request=request if structured else None
            )
            result = []
            output_bytes = 0
            stream = provider.stream(messages, before_start=guard)
            try:
                async for part in stream:
                    result.append(part)
                    output_bytes += len(part.encode())
                    if output_bytes > min(_MAX_ANSWER_BYTES, MAX_BATCH_BYTES):
                        raise BoundaryError("authorization_unavailable")
            finally:
                await stream.aclose()
            if structured:
                if context.isolated_answer_profile is not None and context.authorization_guard is not None:
                    context.authorization_guard()
                rendered = render_study(context, "".join(result), request, permit)
                if rendered.citation_indexes is not None:
                    refs = [refs[index] for index in rendered.citation_indexes]
                saved = await asyncio.to_thread(save, context, permit, rendered.text, refs, structure=rendered.structure)
                if rendered.failed:
                    error = _error("INVALID_ANSWER_STRUCTURE")
                    error.detail.update(excerpts=rendered.text, citations=refs)
                    if saved.study_processing is not None:
                        error.detail["study_processing"] = saved.study_processing.model_dump()
                    raise error
                return saved
            answer, claims = finalize_protected_answer("".join(result), refs, context.question)
            return await asyncio.to_thread(save, context, permit, answer, refs, claims)
    except asyncio.CancelledError:
        await _fail_safely(context, provider)
        raise
    except Exception as exc:
        error = _mapped(exc)
        await _fail_safely(context, provider, error.detail['code'])
        processing = processing_for_error(context, error.detail["code"])
        if processing is not None:
            error.detail.setdefault("study_processing", processing)
        if settings.LLM_PROVIDER.lower() == "qwen" and check_keyword_safety(context.question).level in (
            SafetyLevel.EMERGENCY, SafetyLevel.DANGEROUS,
        ):
            error.detail["message"] = build_medical_safety_notice(context.question) + "\n\n" + error.detail["message"]
        raise error from None


def fail_operation(context, *, outcome_unknown=False, failure_code=None):
    with context.factory() as db:
        operation = (
            db.query(ChatOperation)
            .filter_by(
                id=context.operation_id,
                attempt_id=context.operation_attempt,
                state="running",
            )
            .with_for_update()
            .one_or_none()
        )
        if operation is not None:
            operation.state = "unknown" if outcome_unknown else "failed"
            processing = processing_for_error(context, failure_code)
            # Unproven failures can expose their state, not source or retrieval counts.
            operation.result = {"study_processing": processing} if processing else None
            if not outcome_unknown and failure_code in ('NO_DOCUMENTS', 'NO_MATCH'):
                operation.result = {**(operation.result or {}), 'code': failure_code}
                origin = db.get(Message, operation.user_message_id)
                if origin and origin.conversation_id == operation.conversation_id:
                    origin.meta = {**(origin.meta or {}), 'retrieval_failure': failure_code}
            operation.partial_content, operation.partial_metadata = None, None
            db.commit()


async def _fail_safely(context, provider, failure_code=None):
    # A later recovery GET must retain upstream uncertainty even if the SSE terminal was lost.
    outcome_unknown = bool(context.isolated_answer_profile is None and provider is not None and provider.outcome_unknown)
    try:
        await asyncio.to_thread(fail_operation, context, outcome_unknown=outcome_unknown, failure_code=failure_code)
    except Exception:
        pass


def _event(payload):
    return (
        "data: "
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        + "\n\n"
    ).encode()


class ProtectedRAGStream(Response):
    media_type = "text/event-stream"

    def __init__(self, context, service):
        super().__init__(
            content=b"",
            media_type=self.media_type,
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        self.context, self.service = context, service
        self.raw_headers = [
            (key, value)
            for key, value in self.raw_headers
            if key.lower() != b"content-length"
        ]

    async def __call__(self, scope, receive, send):
        context = self.context
        from app.api.v1.chat_streaming import _active_streams, _explicit_stops

        task = asyncio.current_task()
        if task is not None:
            _active_streams[context.operation_attempt] = task
        provider = provider_stream = None
        prefix = ""
        structured = False
        monitor = None
        started = False
        try:

            async def watch_disconnect():
                while True:
                    event = await receive()
                    if event.get("type") == "http.disconnect":
                        if task is not None:
                            task.cancel()
                        return

            monitor = asyncio.create_task(watch_disconnect())
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": self.raw_headers,
                }
            )
            started = True
            await send(
                {
                    "type": "http.response.body",
                    "body": _event(
                        {
                            "type": "start",
                            "conversation_id": context.conversation_id,
                            "attempt_id": context.operation_attempt,
                        }
                    ),
                    "more_body": True,
                }
            )
            structured = settings.LLM_PROVIDER.lower() == "qwen"
            high_risk = check_keyword_safety(context.question).level in (SafetyLevel.EMERGENCY, SafetyLevel.DANGEROUS)
            prefix = build_medical_safety_notice(context.question) + "\n\n" if high_risk else ""
            if structured and prefix:
                # This deterministic safety text contains no evidence and creates no partial.
                await send({"type": "http.response.body",
                            "body": _event({"type": "chunk", "content": prefix}), "more_body": True})
            pool = protected_chat_capacity()
            with pool.acquire() as slot:
                request, permit = await claim(context, self.service, pool, slot)
                refs = await asyncio.to_thread(citations, context, request, permit)
                provider, messages, guard = provider_and_messages(
                    context, pool, slot, permit, self.service, request=request if structured else None
                )
                count = 0

                async def handoff(payload, *, structure=None, key=None):
                    nonlocal count
                    count += 1
                    if count > settings.PROTECTED_RAG_MAX_BATCHES:
                        raise BoundaryError("authorization_unavailable")
                    body = _event(payload)

                    async def bounded(factory):
                        if not provider.outcome_unknown:
                            return await factory()
                        remaining = provider.remaining_seconds()
                        if remaining <= 0:
                            raise ProviderOutcomeUnknown("provider deadline")
                        try:
                            return await asyncio.wait_for(factory(), timeout=remaining)
                        except TimeoutError:
                            raise ProviderOutcomeUnknown("provider deadline") from None

                    if context.operation_attempt in _handoff_stops:
                        raise BoundaryError("access_changed")
                    pending = PendingHandoff(asyncio.Event())
                    _handoffs[context.operation_attempt] = pending
                    try:
                        authorized = await bounded(
                            lambda: asyncio.to_thread(
                                publish, context, permit, key or "stream-" + str(count), body
                            )
                        )
                        await bounded(
                            lambda: send(
                                {
                                    "type": "http.response.body",
                                    "body": authorized,
                                    "more_body": True,
                                }
                            )
                        )
                        if (payload.get("type") == "chunk" and not context.grounded_answer
                            and (not structured or structure is not None)):
                            kwargs = {"structure": structure} if structure is not None else {}
                            await bounded(lambda: asyncio.to_thread(
                                acknowledge_chunk, context, permit, count, body, refs, **kwargs))
                    except BaseException:
                        pending.failed = True
                        raise
                    finally:
                        pending.done.set()
                        if _handoffs.get(context.operation_attempt) is pending:
                            _handoffs.pop(context.operation_attempt, None)

                model_parts = []
                visible = VisibleAnswerStream()
                if high_risk and not structured:
                    await handoff({"type": "chunk", "content": prefix})
                provider_stream = provider.stream(messages, before_start=guard)
                model_text = False
                output_bytes = 0
                async for part in provider_stream:
                    model_parts.append(part)
                    output_bytes += len(part.encode())
                    if output_bytes > min(_MAX_ANSWER_BYTES, MAX_BATCH_BYTES):
                        raise BoundaryError("authorization_unavailable")
                    public_part = visible.feed(part) if not structured else ""
                    if public_part:
                        model_text = model_text or bool(public_part.strip())
                        await handoff({"type": "chunk", "content": public_part})
                if structured:
                    rendered = render_study(context, "".join(model_parts), request, permit)
                    if rendered.citation_indexes is not None:
                        refs = [refs[index] for index in rendered.citation_indexes]
                    if rendered.failed:
                        result = await asyncio.to_thread(
                            save, context, permit, rendered.text, refs, structure=rendered.structure,
                        )
                        detail = _error("INVALID_ANSWER_STRUCTURE").detail
                        if result.study_processing is not None:
                            detail["study_processing"] = result.study_processing.model_dump()
                        detail["message"] = prefix + detail["message"]
                        await handoff({"type": "error", **detail, "excerpts": rendered.text, "citations": refs},
                                      key="structured-error")
                        await send({"type": "http.response.body", "body": b"", "more_body": False})
                        return
                    chunk = {"type": "chunk", "content": rendered.text.removeprefix(prefix),
                             "answer_structure": rendered.structure}
                    if not context.grounded_answer:
                        await handoff(chunk, structure=rendered.structure)
                    result = await asyncio.to_thread(
                        save, context, permit, rendered.text, refs, structure=rendered.structure,
                    )
                    if context.grounded_answer:
                        await handoff(chunk, structure=rendered.structure)
                else:
                    if not model_text:
                        raise BoundaryError("authorization_unavailable")
                    if not high_risk:
                        notice = "\n\n" + build_medical_safety_notice(context.question)
                        await handoff({"type": "chunk", "content": notice})
                    answer, claims = finalize_protected_answer("".join(model_parts), refs, context.question)
                    result = await asyncio.to_thread(save, context, permit, answer, refs, claims)
                for citation in refs:
                    await handoff({"type": "citation", "citation": citation})
                await handoff(
                    {
                        "type": "done",
                        "conversation_id": context.conversation_id,
                        "citations": refs,
                        "used_knowledge_base": result.used_knowledge_base,
                        "answer": result.response,
                        "claim_support": [item.model_dump() for item in result.claim_support],
                        **({"study_processing": result.study_processing.model_dump()} if result.study_processing else {}),
                    }
                )
                await send(
                    {"type": "http.response.body", "body": b"", "more_body": False}
                )
        except asyncio.CancelledError:
            await _fail_safely(context, provider)
            if context.operation_attempt in _explicit_stops:
                try:
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                except (OSError, RuntimeError):
                    pass
                return
            raise
        except Exception as exc:
            error = _mapped(exc)
            await _fail_safely(context, provider, error.detail['code'])
            processing = processing_for_error(context, error.detail["code"])
            if processing is not None:
                error.detail["study_processing"] = processing
            if structured and prefix:
                error.detail["message"] = prefix + error.detail["message"]
            if not started:
                await send(
                    {
                        "type": "http.response.start",
                        "status": error.status_code,
                        "headers": self.raw_headers,
                    }
                )
            await send(
                {
                    "type": "http.response.body",
                    "body": _event({"type": "error", **error.detail}),
                    "more_body": False,
                }
            )
        finally:
            if monitor is not None:
                monitor.cancel()
                try:
                    await monitor
                except asyncio.CancelledError:
                    pass
            if provider_stream is not None:
                await provider_stream.aclose()
            if _active_streams.get(context.operation_attempt) is task:
                _active_streams.pop(context.operation_attempt, None)
                _explicit_stops.discard(context.operation_attempt)
                _handoff_stops.discard(context.operation_attempt)
