from __future__ import annotations

import json
from typing import Any, AsyncGenerator

from app.ai.llm import get_llm
from app.ai.rag.rag_service import rag_service
from app.ai.rag.claim_support import split_claim_support
from app.ai.rag.safety import append_medical_safety_notice
from app.db.models import User

MEDICAL_CHAT_SYSTEM_PROMPT = "你是一个专业的医疗AI助手，请用通俗易懂的语言回答用户的医疗问题。如果遇到不确定的问题，请建议用户咨询专业医生。"


def sse_done(conversation_id: int, citations: list[dict[str, Any]], used_knowledge_base: bool, fallback_reason: str | None = None, *, kg_used: bool = False, kg_hits: list[dict[str, Any]] | None = None, kg_citations: list[dict[str, Any]] | None = None, answer: str | None = None, evidence_matrix: dict[str, Any] | None = None, claim_support: list[dict[str, Any]] | None = None, workspace_id: int | None = None, workspace_key: str | None = None, workspace_display_name: str | None = None, workspace_source: str | None = None, retrieval_summary: dict[str, Any] | None = None) -> str:
    payload = {'type': 'done', 'retrieval_summary': retrieval_summary, 'conversation_id': conversation_id, 'citations': citations, 'used_knowledge_base': used_knowledge_base, 'fallback_reason': fallback_reason, 'kg_used': kg_used, 'kg_hits': kg_hits or [], 'kg_citations': kg_citations or [], 'answer': answer, 'evidence_matrix': evidence_matrix, 'claim_support': claim_support or [], 'workspace_id': workspace_id, 'workspace_key': workspace_key, 'workspace_display_name': workspace_display_name, 'workspace_source': workspace_source}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def stream_metadata(citations: list[dict[str, Any]], used_knowledge_base: bool, fallback_reason: str | None, *, kg_used: bool = False, kg_hits: list[dict[str, Any]] | None = None, kg_citations: list[dict[str, Any]] | None = None, duration: float | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    metadata = {'citations': citations, 'used_knowledge_base': used_knowledge_base, 'fallback_reason': fallback_reason, 'kg_used': kg_used, 'kg_hits': kg_hits or [], 'kg_citations': kg_citations or []}
    if extra:
        metadata.update(extra)
    if duration is not None:
        metadata["duration"] = duration
    return metadata


def normalize_rag_result(result: Any) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    citations = result.citation_dicts()
    answer, claim_support = split_claim_support(result.answer, citations)
    metadata = stream_metadata(
        citations,
        result.used_knowledge_base,
        result.fallback_reason,
        kg_used=result.kg_used,
        kg_hits=result.kg_hits,
        kg_citations=result.kg_citations,
    )
    if getattr(result, "retrieval_summary", None) is not None:
        metadata["retrieval_summary"] = result.retrieval_summary
    metadata["claim_support"] = claim_support
    return answer, claim_support, metadata


async def rag_query_with_context(service, question: str, *, conversation_history, current_user: User, collection: str | None = None, multi_doc_mode: bool = False, metrics_store=None):
    return await service.query(question, conversation_history=conversation_history, user_id=current_user.id, team_value=current_user.team_value, role="guest" if getattr(current_user, "is_guest", False) else current_user.role, collection=collection, multi_doc_mode=multi_doc_mode, metrics_store=metrics_store, retain_for_publication=True)


async def stream_direct_llm_answer(messages: list[dict[str, str]], question: str) -> AsyncGenerator[str, None]:
    full_response = ""
    async for chunk in get_llm().stream_chat(messages):
        full_response += chunk
        yield chunk
    safety_suffix = append_medical_safety_notice(full_response, question)[len(full_response):]
    if safety_suffix:
        yield safety_suffix


async def stream_rag_answer(question: str, plan: Any, service=rag_service, *, user_id: int | None = None,
                            collection: str | None = None) -> AsyncGenerator[str, None]:
    stream = service.stream_query(question, plan=plan, user_id=user_id, collection=collection, retain_for_publication=True)
    try:
        async for chunk in stream:
            yield chunk
    finally:
        await stream.aclose()
