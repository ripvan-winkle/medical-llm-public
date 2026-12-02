from __future__ import annotations

import re
from typing import Any, AsyncGenerator

from app.ai.rag.rag_composer import ensure_answer_layers, sanitize_inline_citations
from app.ai.rag.rag_types import RAGAnswer
from app.ai.rag.safety import append_medical_safety_notice


async def stream_query(
    service: Any, question: str, top_k: int | None = None, *, plan=None,
    conversation_history: list[dict[str, str]] | None = None, user_id: int | None = None,
    team_value: str | None = None, role: str = "user",
    excluded_source_datasets: list[str] | None = None, collection: str | None = None,
    multi_doc_mode: bool = False, metrics_store: Any | None = None,
    retain_for_publication: bool = False,
) -> AsyncGenerator[str, None]:
    query_plan = plan or await service.build_query_plan(
        question, top_k=top_k, conversation_history=conversation_history,
        user_id=user_id, team_value=team_value, role=role,
        excluded_source_datasets=excluded_source_datasets, collection=collection,
        multi_doc_mode=multi_doc_mode, metrics_store=metrics_store,
    )
    from app.ai.rag.plan_integrity import verify_plan
    from app.services.evidence_admission_service import EvidenceAdmissionError
    if not verify_plan(query_plan, user_id, collection):
        raise EvidenceAdmissionError("Untrusted or mismatched RAG plan")
    if query_plan.fallback_answer is not None:
        yield query_plan.fallback_answer
        return
    if query_plan.citations:
        from app.ai.rag.admission import admit_citations
        from app.core.config import settings
        from app.services.evidence_admission_runtime import AdmissionLease, run_admitted_stream
        attempt_id = await admit_citations(user_id, collection, query_plan.citations)
        lease = AdmissionLease(attempt_id)
        query_plan.admission_lease = lease
        chunks = run_admitted_stream(lease, lambda: service.llm.stream_chat(query_plan.messages),
                                     timeout=settings.EVIDENCE_MODEL_WAIT_SECONDS,
                                     retain_for_publication=retain_for_publication)
    else:
        chunks = service.llm.stream_chat(query_plan.messages)
    answer = ""
    opening = ""
    opening_decided = False
    conclusion_heading = "## 结论"
    try:
        async for chunk in chunks:
            answer += chunk
            if opening_decided:
                yield chunk
                continue
            opening += chunk
            stripped_opening = opening.lstrip()
            if conclusion_heading.startswith(stripped_opening):
                continue
            opening_decided = True
            if not stripped_opening.startswith(conclusion_heading):
                yield f"{conclusion_heading}\n"
            yield opening
            opening = ""
    finally:
        if hasattr(chunks, "aclose"):
            await chunks.aclose()
    if not opening_decided:
        stripped_opening = opening.lstrip()
        if not stripped_opening.startswith(conclusion_heading):
            yield f"{conclusion_heading}\n"
        if opening:
            yield opening
    safety_suffix = append_medical_safety_notice(answer, question)[len(answer):]
    if safety_suffix:
        yield safety_suffix
    if not re.search(r"^##\s+查看证据\s*$", answer, flags=re.MULTILINE):
        yield "\n\n## 查看证据\n本回答基于已检索到的知识库资料，具体来源见下方引用。"


async def query(
    service: Any, question: str, top_k: int | None = None,
    conversation_history: list[dict[str, str]] | None = None, user_id: int | None = None,
    team_value: str | None = None, role: str = "user", query_type: str | None = None,
    kg_allowed_query_types: list[str] | None = None,
    excluded_source_datasets: list[str] | None = None, collection: str | None = None,
    multi_doc_mode: bool = False, metrics_store: Any | None = None,
    retain_for_publication: bool = False,
):
    plan = await service.build_query_plan(
        question, top_k=top_k, conversation_history=conversation_history,
        user_id=user_id, team_value=team_value, role=role, query_type=query_type,
        kg_allowed_query_types=kg_allowed_query_types,
        excluded_source_datasets=excluded_source_datasets, collection=collection,
        multi_doc_mode=multi_doc_mode, metrics_store=metrics_store,
    )
    if plan.fallback_answer is not None:
        return RAGAnswer(
            answer=plan.fallback_answer, citations=[], used_knowledge_base=False,
            fallback_reason=plan.fallback_reason, kg_used=plan.kg_used,
            original_query=plan.original_query, contextual_query=plan.contextual_query,
            rewritten_queries=plan.rewritten_queries, retrieval_mode=plan.retrieval_mode,
            kg_attempted=plan.kg_attempted,
            kg_hits=plan.kg_hits, kg_citations=plan.kg_citations,
            evidence_matrix=plan.evidence_matrix, retrieval_summary=plan.retrieval_summary,
        )
    if user_id is not None:
        from app.ai.rag.plan_integrity import verify_plan
        from app.services.evidence_admission_service import EvidenceAdmissionError
        if not verify_plan(plan, user_id, collection):
            raise EvidenceAdmissionError("Untrusted or mismatched RAG plan")
    if plan.citations:
        from app.ai.rag.admission import admit_citations
        from app.core.config import settings
        from app.services.evidence_admission_runtime import run_admitted_call_for_publication
        attempt_id = await admit_citations(user_id, collection, plan.citations)
        generated, lease = await run_admitted_call_for_publication(
            attempt_id, lambda: service.llm.achat(plan.messages), timeout=settings.EVIDENCE_MODEL_WAIT_SECONDS)
        if not retain_for_publication:
            await lease.finish_consumer()
    else:
        generated = await service.llm.achat(plan.messages)
    response = append_medical_safety_notice(generated, question)
    response = ensure_answer_layers(response, has_knowledge_base=True)
    return RAGAnswer(
        admission_lease=lease if plan.citations and retain_for_publication else None,
        answer=sanitize_inline_citations(response, len(plan.citations)), citations=plan.citations,
        used_knowledge_base=True, kg_used=plan.kg_used, kg_hits=plan.kg_hits,
        original_query=plan.original_query, contextual_query=plan.contextual_query,
        rewritten_queries=plan.rewritten_queries, retrieval_mode=plan.retrieval_mode,
        kg_attempted=plan.kg_attempted,
        kg_citations=plan.kg_citations, evidence_matrix=plan.evidence_matrix,
        retrieval_summary=plan.retrieval_summary,
    )
