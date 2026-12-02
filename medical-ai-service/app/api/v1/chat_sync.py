from __future__ import annotations

from app.services.evidence_admission_service import admitted_publication

from app.ai.rag.rag_service import rag_service
from app.ai.rag.safety import append_medical_safety_notice
from app.ai.llm import get_llm
from app.ai.agent.medical_agent import medical_agent
from app.api.v1.chat_shared import MEDICAL_CHAT_SYSTEM_PROMPT, normalize_rag_result, rag_query_with_context
from app.db.models import User
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.chat_service import add_message, get_or_create_conversation
from app.services.guest_access_service import chat_history
from app.services.workspace_service import resolve_workspace_for_conversation
from app.services.chat_operation_service import finish_operation, prepare_operation


async def run_ai_chat(
    request: ChatRequest,
    current_user: User,
    db,
    *,
    get_llm_fn=get_llm,
) -> ChatResponse:
    operation = prepare_operation(db, current_user, request, "ai-chat", workspace=False) if request.operation_id else None
    if operation and operation.replay is not None:
        return ChatResponse.model_validate(operation.replay)
    if operation:
        conversation, history = operation.conversation, operation.history
    else:
        conversation = get_or_create_conversation(db, current_user.id, request.message, request.conversation_id)
        history = chat_history(db, current_user, conversation.id, request.history_dicts())
        add_message(db, conversation.id, "user", request.message, endpoint="ai-chat")
    messages = [
        {"role": "system", "content": MEDICAL_CHAT_SYSTEM_PROMPT},
        *history,
        {"role": "user", "content": request.message},
    ]
    try:
        response = await get_llm_fn().achat(messages)
    except BaseException:
        if operation:
            finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint="ai-chat", content="", metadata=None, result=None, interrupted=True)
        raise
    response = append_medical_safety_notice(response, request.message)
    result = ChatResponse(response=response, conversation_id=conversation.id)
    if operation:
        if not finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint="ai-chat", content=response, metadata=None, result=result.model_dump()):
            raise RuntimeError("Operation has been superseded")
    else:
        add_message(db, conversation.id, "assistant", response, endpoint="ai-chat", generation_completed=True)
    return result


async def run_rag_chat(
    request: ChatRequest,
    current_user: User,
    db,
    *,
    rag_service_obj=rag_service, metrics_store=None,
) -> ChatResponse:
    operation = prepare_operation(db, current_user, request, "rag-chat", workspace=True) if request.operation_id else None
    if operation and operation.replay is not None:
        return ChatResponse.model_validate(operation.replay)
    if operation:
        conversation, history = operation.conversation, operation.history
        assert operation.workspace is not None
        collection = operation.workspace.workspace.collection
    else:
        conversation = get_or_create_conversation(db, current_user.id, request.message, request.conversation_id)
        history = chat_history(db, current_user, conversation.id, request.history_dicts())
        collection = resolve_workspace_for_conversation(db, current_user, conversation, workspace_key=request.workspace_key).workspace.collection
        add_message(db, conversation.id, "user", request.message, endpoint="rag-chat")
    try:
        result = await rag_query_with_context(
        rag_service_obj,
        request.message,
        conversation_history=history,
        current_user=current_user,
        collection=collection,
        multi_doc_mode=request.multi_doc_mode,
        metrics_store=metrics_store,
        )
    except BaseException:
        if operation:
            finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint="rag-chat", content="", metadata=None, result=None, interrupted=True)
        raise
    async with admitted_publication(result, current_user.id, conversation.id):
        answer, claim_support, metadata = normalize_rag_result(result)
        metadata["evidence_matrix"] = result.evidence_matrix.to_dict() if result.evidence_matrix else None
        response = ChatResponse(
            response=answer,
            conversation_id=conversation.id,
            citations=result.citation_dicts(),
            used_knowledge_base=result.used_knowledge_base,
            fallback_reason=result.fallback_reason,
            retrieval_summary=getattr(result, "retrieval_summary", None),
            kg_used=result.kg_used,
            kg_hits=result.kg_hits,
            kg_citations=result.kg_citations,
            evidence_matrix=result.evidence_matrix.to_dict() if result.evidence_matrix else None,
            claim_support=claim_support,
        )
        if operation:
            if not finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint="rag-chat", content=answer, metadata=metadata, result=response.model_dump()):
                raise RuntimeError("Operation has been superseded")
        else:
            add_message(db, conversation.id, "assistant", answer, endpoint="rag-chat", metadata=metadata, generation_completed=True)
        return response


async def run_agent_chat(
    request: ChatRequest,
    current_user: User,
    db,
    *,
    medical_agent_obj=medical_agent,
) -> ChatResponse:
    operation = prepare_operation(db, current_user, request, "agent-chat", workspace=True) if request.operation_id else None
    if operation and operation.replay is not None:
        return ChatResponse.model_validate(operation.replay)
    if operation:
        conversation, history = operation.conversation, operation.history
        workspace_resolution = operation.workspace
        assert workspace_resolution is not None
    else:
        conversation = get_or_create_conversation(db, current_user.id, request.message, request.conversation_id)
        workspace_resolution = resolve_workspace_for_conversation(db, current_user, conversation, workspace_key=request.workspace_key)
        history = chat_history(db, current_user, conversation.id, request.history_dicts())
        add_message(db, conversation.id, "user", request.message, endpoint="agent-chat")
    try:
        result = await medical_agent_obj.run(
        request.message,
        conversation_history=history,
        user_id=current_user.id,
        team_value=current_user.team_value,
        role="guest" if getattr(current_user, "is_guest", False) else current_user.role,
        collection=workspace_resolution.workspace.collection,
        retain_for_publication=True,
        )
    except BaseException:
        if operation:
            finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint="agent-chat", content="", metadata=None, result=None, interrupted=True)
        raise
    async with admitted_publication(result, current_user.id, conversation.id):
        answer, claim_support, metadata = normalize_rag_result(result)
        metadata["workspace"] = {
            "id": workspace_resolution.workspace.id,
            "key": workspace_resolution.workspace.key,
            "display_name": workspace_resolution.workspace.display_name,
            "source": workspace_resolution.source,
        }
        response = ChatResponse(
            response=answer,
            conversation_id=conversation.id,
            citations=result.citation_dicts(),
            used_knowledge_base=result.used_knowledge_base,
            fallback_reason=result.fallback_reason,
            retrieval_summary=getattr(result, "retrieval_summary", None),
            kg_used=result.kg_used,
            kg_hits=result.kg_hits,
            kg_citations=result.kg_citations,
            claim_support=claim_support,
            workspace_id=workspace_resolution.workspace.id,
            workspace_key=workspace_resolution.workspace.key,
            workspace_display_name=workspace_resolution.workspace.display_name,
            workspace_source=workspace_resolution.source,
        )
        if operation:
            if not finish_operation(db, operation.operation, attempt_id=operation.attempt_id, endpoint="agent-chat", content=answer, metadata=metadata, result=response.model_dump()):
                raise RuntimeError("Operation has been superseded")
        else:
            add_message(db, conversation.id, "assistant", answer, endpoint="agent-chat", metadata=metadata, generation_completed=True)
        return response
