from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from app.ai.kg.kg_retriever import KGRetrieveResult, kg_retriever
from app.ai.llm import get_llm
from app.ai.rag.hybrid_search import HybridSearcher, ensure_hybrid_index, rrf_fuse
from app.ai.rag.retrieval_trace import traced_plan, record_stage, record_scope, record_degradation
from app.ai.rag.reranker import get_reranker
from app.ai.rag.safety import SafetyLevel, check_keyword_safety
from app.core.config import settings
from app.services.permission_service import (
    ROLE_USER,
    build_milvus_exclusion_filter,
    build_milvus_permission_filter,
    filter_docs_by_permission,
)
from .rag_composer import (
    build_non_kb_fallback_answer,
    build_safety_risk_answer,
    enrich_citations,
    format_kg_context,
    partition_display_citations,
)

logger = logging.getLogger(__name__)


def _doc_matches_excluded_source_datasets(
    document: dict[str, Any],
    excluded_source_datasets: list[str] | None = None,
) -> bool:
    if not excluded_source_datasets:
        return True
    metadata = document.get("metadata") or {}
    source_dataset = str(metadata.get("source_dataset") or "").strip()
    return source_dataset not in excluded_source_datasets


def _filter_docs_by_collection(
    documents: list[dict[str, Any]],
    collection: str | None,
) -> list[dict[str, Any]]:
    if collection is None:
        return documents
    return [
        document
        for document in documents
        if (document.get("metadata") or {}).get("collection") == collection
    ]


_doc_matches_excluded_source_datasets = doc_matches_excluded_source_datasets = _doc_matches_excluded_source_datasets
_filter_docs_by_collection = filter_docs_by_collection = _filter_docs_by_collection


async def call_async_with_optional_excluded_source_datasets(
    func: Any,
    *args: Any,
    excluded_source_datasets: list[str] | None = None,
    **kwargs: Any,
) -> Any:
    return await func(*args, excluded_source_datasets=excluded_source_datasets, **kwargs)


def call_sync_with_optional_excluded_source_datasets(
    func: Any,
    *args: Any,
    excluded_source_datasets: list[str] | None = None,
    collection: str | None = None,
    **kwargs: Any,
) -> Any:
    kwargs["excluded_source_datasets"] = excluded_source_datasets
    kwargs["collection"] = collection
    return func(*args, **kwargs)


_call_async_with_optional_excluded_source_datasets = call_async_with_optional_excluded_source_datasets
_call_sync_with_optional_excluded_source_datasets = call_sync_with_optional_excluded_source_datasets


def _format_history_for_prompt(history: list[dict[str, str]], max_history_turns: int = 5) -> str:
    recent = history[-max_history_turns * 2:]
    lines: list[str] = []
    for item in recent:
        role = "用户" if item.get("role") == "user" else "助手"
        content = str(item.get("content") or "").strip()[:200]
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


def build_contextual_query(
    question: str,
    conversation_history: list[dict[str, str]] | None = None,
    llm: Any | None = None,
    max_history_turns: int = 5,
) -> str:
    question = (question or "").strip()
    if not question or not conversation_history:
        return question

    history_text = _format_history_for_prompt(conversation_history, max_history_turns=max_history_turns)
    if not history_text:
        return question

    prompt = f"""根据对话历史，将用户最新追问改写为一个独立、完整、适合医学知识库检索的查询。
如果最新问题已经独立完整，请原样返回。不要解释，不要编号。

对话历史：
{history_text}

用户最新问题：{question}

独立检索查询："""
    llm = llm or get_llm()
    try:
        response = llm.chat([{"role": "user", "content": prompt}])
        rewritten = (response or "").strip().splitlines()[0].strip()
        return rewritten or question
    except Exception as exc:
        logger.warning("Contextual query rewrite failed, fallback to original query: %s", exc)
        return question


async def retrieve_kg_context(
    question: str,
    *,
    user_id: int | None = None,
    team_value: str | None = None,
    role: str = ROLE_USER,
    query_type: str | None = None,
    kg_allowed_query_types: list[str] | None = None,
) -> Any:
    if role == "guest":
        return KGRetrieveResult(kg_used=False, fallback_reason="guest_scope")
    if not settings.RAG_KG_ENABLED or user_id is None or team_value is None:
        return KGRetrieveResult(kg_used=False, fallback_reason="disabled")
    return await kg_retriever.retrieve(
        question,
        user_id=user_id,
        team_value=team_value,
        role=role,
        query_type=query_type,
        allowed_query_types=kg_allowed_query_types,
    )


def dense_search(
    service: Any,
    question: str,
    retrieval_k: int,
    user_id: int | None = None,
    team_value: str | None = None,
    role: str = ROLE_USER,
    excluded_source_datasets: list[str] | None = None,
    collection: str | None = None,
) -> list[dict[str, Any]]:
    store = service.vector_store_for(collection) if hasattr(service, "vector_store_for") else service.vector_store
    filter_clauses: list[str] = []
    if user_id is not None and team_value is not None:
        filter_clauses.append(
            f'({build_milvus_permission_filter(user_id=user_id, team_value=team_value, role=role)})'
        )
    exclusion_filter = build_milvus_exclusion_filter(excluded_source_datasets=excluded_source_datasets)
    if exclusion_filter:
        filter_clauses.append(f"({exclusion_filter})")
    if collection is not None and user_id is not None and team_value is not None:
        filter_clauses.append(
            f'(metadata["collection"] == {json.dumps(collection, ensure_ascii=False)})'
        )
    filter_expr = " && ".join(filter_clauses) if filter_clauses else None
    primary = (store.similarity_search(question, top_k=retrieval_k) if filter_expr is None
               else store.similarity_search(question, top_k=retrieval_k, filter_expr=filter_expr))
    validator = getattr(service, "filter_scoped_documents", None)
    if callable(validator):
        primary = validator(collection, user_id, primary)
    lookup = getattr(service, "legacy_documents_for", None)
    verified = lookup(collection, user_id) if callable(lookup) else []
    if not verified:
        return primary
    expected = {str(row["id"]): row for row in verified}
    id_filter = "id in [" + ", ".join(json.dumps(value) for value in expected) + "]"
    scoped_filter = f"({id_filter}) && ({filter_expr})" if filter_expr else id_filter
    legacy_hits = service.vector_store.similarity_search(question, top_k=min(retrieval_k, len(expected)), filter_expr=scoped_filter)
    safe_hits = [hit for hit in legacy_hits if str(hit.get("id")) in expected
                 and hit.get("content") == expected[str(hit.get("id"))].get("content")
                 and hit.get("metadata") == expected[str(hit.get("id"))].get("metadata")]
    return sorted(primary + safe_hits, key=lambda item: float(item.get("score") or 0), reverse=True)[:retrieval_k]


async def hybrid_search(
    service: Any,
    question: str,
    retrieval_k: int,
    user_id: int | None = None,
    team_value: str | None = None,
    role: str = ROLE_USER,
    excluded_source_datasets: list[str] | None = None,
    collection: str | None = None,
) -> list[dict[str, Any]]:
    sparse_top_k = retrieval_k * 4 if excluded_source_datasets else retrieval_k
    dense_docs = dense_search(
        service,
        question,
        retrieval_k,
        user_id=user_id,
        team_value=team_value,
        role=role,
        excluded_source_datasets=excluded_source_datasets,
        collection=collection,
    )
    store = service.vector_store_for(collection) if hasattr(service, "vector_store_for") else service.vector_store
    searcher = await ensure_hybrid_index(store)
    sparse_docs = [
        doc
        for doc in searcher.search(question, top_k=sparse_top_k)
        if _doc_matches_excluded_source_datasets(doc, excluded_source_datasets)
    ]
    if user_id is not None and team_value is not None:
        sparse_docs = filter_docs_by_permission(
            sparse_docs,
            user_id=user_id,
            team_value=team_value,
            role=role,
        )
    sparse_docs = _filter_docs_by_collection(sparse_docs, collection)
    validator = getattr(service, "filter_scoped_documents", None)
    if callable(validator):
        sparse_docs = validator(collection, user_id, sparse_docs)
    lookup = getattr(service, "legacy_documents_for", None)
    legacy_docs = lookup(collection, user_id) if callable(lookup) else []
    if legacy_docs:
        legacy_searcher = HybridSearcher()
        legacy_searcher.build_index(legacy_docs)
        sparse_docs.extend(legacy_searcher.search(question, top_k=sparse_top_k))
    return rrf_fuse(
        dense_docs,
        sparse_docs,
        top_k=retrieval_k,
        rrf_k=settings.RRF_K,
        dense_weight=settings.RAG_DENSE_WEIGHT,
        sparse_weight=settings.RAG_SPARSE_WEIGHT,
    )


async def retrieve(
    service: Any,
    question: str,
    top_k: int | None = None,
    user_id: int | None = None,
    team_value: str | None = None,
    role: str = ROLE_USER,
    excluded_source_datasets: list[str] | None = None,
    collection: str | None = None,
    multi_doc_mode: bool = False,
    final_top_k: int | None = None,
) -> list[Any]:
    from app.ai.rag.rag_types import RAGCitation

    retrieval_started = time.monotonic()
    record_scope(collection)
    result_limit = final_top_k or top_k or settings.RAG_TOP_K
    retrieval_k = retrieval_candidate_limit(
        result_limit,
        excluded_source_datasets=excluded_source_datasets,
    )
    if settings.RAG_HYBRID_ENABLED:
        try:
            if user_id is not None and team_value is not None:
                hybrid_kwargs = {}
                hybrid_kwargs["collection"] = collection
                docs = await call_async_with_optional_excluded_source_datasets(
                    service._hybrid_search,
                    question,
                    retrieval_k,
                    user_id,
                    team_value,
                    role,
                    excluded_source_datasets=excluded_source_datasets,
                    **hybrid_kwargs,
                )
            else:
                docs = await call_async_with_optional_excluded_source_datasets(
                    service._hybrid_search,
                    question,
                    retrieval_k,
                    excluded_source_datasets=excluded_source_datasets,
                )
        except Exception as exc:
            record_degradation("hybrid_to_dense")
            logger.warning("Hybrid retrieval failed, fallback to dense retrieval: %s", exc)
            docs = call_sync_with_optional_excluded_source_datasets(
                service._dense_search,
                question,
                retrieval_k,
                user_id=user_id,
                team_value=team_value,
                role=role,
                excluded_source_datasets=excluded_source_datasets,
                collection=collection,
            )
    else:
        docs = call_sync_with_optional_excluded_source_datasets(
            service._dense_search,
            question,
            retrieval_k,
            user_id=user_id,
            team_value=team_value,
            role=role,
            excluded_source_datasets=excluded_source_datasets,
            collection=collection,
        )

    if user_id is not None and team_value is not None:
        docs = filter_docs_by_permission(docs, user_id=user_id, team_value=team_value, role=role)
    docs = _filter_docs_by_collection(docs, collection)
    record_stage("retrieval", retrieval_started, count=len(docs))
    docs = docs[:settings.RAG_RERANK_INPUT_LIMIT]
    rerank_started = time.monotonic()
    reranked_docs = get_reranker().rerank(question, docs)
    record_stage("rerank", rerank_started, count=len(reranked_docs))
    filtered_docs = [
        doc for doc in reranked_docs
        if float(doc.get("score") or 0) >= settings.RAG_MIN_SCORE
    ]
    validator = getattr(service, "filter_scoped_documents", None)
    if callable(validator):
        filtered_docs = validator(collection, user_id, filtered_docs)
    if multi_doc_mode:
        # Apply after score filtering so the RAG_MIN_SCORE meaning remains unchanged.
        filtered_docs = apply_per_paper_cap(
            filtered_docs,
            cap=settings.RAG_MULTI_DOC_MAX_PER_PAPER,
            limit=result_limit,
        )
    else:
        filtered_docs = filtered_docs[:result_limit]
    return [RAGCitation.from_document(doc) for doc in filtered_docs]


def retrieval_candidate_limit(
    result_limit: int,
    *,
    excluded_source_datasets: list[str] | None = None,
) -> int:
    candidate_limit = max(
        settings.RAG_RETRIEVAL_K,
        settings.RAG_RETRIEVAL_CANDIDATE_LIMIT,
        result_limit * 2,
    )
    if excluded_source_datasets:
        candidate_limit = max(candidate_limit, result_limit * 8)
    return candidate_limit


def _paper_key(document: dict[str, Any]) -> str:
    metadata = document.get("metadata") or {}
    return str(metadata.get("document_id") or metadata.get("filename") or "unknown")


def apply_per_paper_cap(
    candidates: list[dict[str, Any]], *, cap: int | None, limit: int
) -> list[dict[str, Any]]:
    if cap is None or cap < 1:
        return candidates[:limit]
    selected: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for candidate in candidates:
        key = _paper_key(candidate)
        if counts.get(key, 0) < cap and len(selected) < limit:
            selected.append(candidate)
            counts[key] = counts.get(key, 0) + 1
        else:
            deferred.append(candidate)
    # A cap is a diversity preference, not a reason to return fewer high-quality results.
    return (selected + deferred)[:limit]


def dedupe_citations(citations: list[Any]) -> list[Any]:
    seen: set[str] = set()
    deduped: list[Any] = []
    for citation in citations:
        key = citation.vector_id or citation.content
        if key in seen:
            continue
        seen.add(key)
        deduped.append(citation)
    return deduped


@traced_plan
async def build_query_plan(
    service: Any,
    question: str,
    top_k: int | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    user_id: int | None = None,
    team_value: str | None = None,
    role: str = ROLE_USER,
    query_type: str | None = None,
    kg_allowed_query_types: list[str] | None = None,
    excluded_source_datasets: list[str] | None = None,
    collection: str | None = None,
    multi_doc_mode: bool = False,
    metrics_store: Any | None = None,
):
    from app.ai.rag.rag_types import RAGQueryPlan
    safety_result = check_keyword_safety(question)
    if safety_result.level in (SafetyLevel.EMERGENCY, SafetyLevel.DANGEROUS):
        return RAGQueryPlan(
            messages=[],
            citations=[],
            fallback_answer=await build_safety_risk_answer(service, question, safety_result.notice),
            fallback_reason="safety_risk",
            original_query=question,
            contextual_query=question,
            rewritten_queries=[question],
            retrieval_mode=settings.RAG_RETRIEVAL_MODE if settings.RAG_HYBRID_ENABLED else "dense",
        )

    if conversation_history and any(item.get("role") == "assistant" for item in conversation_history):
        record_degradation("unverified_assistant_history_withheld")
        conversation_history = [item for item in conversation_history if item.get("role") != "assistant"]
    contextual_query = build_contextual_query(question, conversation_history, service.llm)
    if settings.RAG_QUERY_REWRITE_ENABLED:
        rewrite_llm = (
            service.llm
            if settings.RAG_QUERY_REWRITE_MODE.lower() in {"full", "cross_lingual"}
            else None
        )
        from app.ai.rag import rag_service as rag_module

        queries = rag_module.rewrite_query(
            contextual_query,
            mode=settings.RAG_QUERY_REWRITE_MODE,
            llm=rewrite_llm,
        )
    else:
        queries = [contextual_query]

    citations: list[Any] = []
    retrieval_started = time.monotonic()
    retrieve_fn = getattr(service, "retrieve")
    multi_doc_kwargs = {"multi_doc_mode": multi_doc_mode}
    for query in queries:
        if user_id is not None and team_value is not None:
            retrieve_kwargs = {}
            retrieve_kwargs["collection"] = collection
            citations.extend(
                await call_async_with_optional_excluded_source_datasets(
                    retrieve_fn,
                    query,
                    top_k=top_k,
                    user_id=user_id,
                    team_value=team_value,
                    role=role,
                    excluded_source_datasets=excluded_source_datasets,
                    **multi_doc_kwargs,
                    **retrieve_kwargs,
                )
            )
        else:
            citations.extend(
                await call_async_with_optional_excluded_source_datasets(
                    retrieve_fn,
                    query,
                    top_k=top_k,
                    excluded_source_datasets=excluded_source_datasets,
                    **multi_doc_kwargs,
                )
            )
    if multi_doc_mode and metrics_store is not None:
        metrics_store.record_stage(stage="multi_doc_retrieval", duration_ms=(time.monotonic() - retrieval_started) * 1000)
    validator = getattr(service, "filter_scoped_documents", None)
    if callable(validator) and user_id is not None:
        verified = validator(collection, user_id, [
            {"id": citation.vector_id, "content": citation.content, "metadata": citation.metadata}
            for citation in citations
        ])
        allowed = {(item.get("id"), item.get("content")) for item in verified}
        citations = [citation for citation in citations if (citation.vector_id, citation.content) in allowed]
    retrieval_candidates = dedupe_citations(citations)[: (top_k or settings.RAG_TOP_K)]
    citations, _hidden_citations = partition_display_citations(
        retrieval_candidates,
        min_score=settings.display_min_score_for(multi_doc_mode=multi_doc_mode),
    )
    enrich_citations(contextual_query, citations)
    evidence_matrix = None
    if multi_doc_mode:
        from app.ai.rag.evidence_matrix import build_evidence_matrix
        from app.ai.rag.multi_doc_organizer import identify_consensus_and_conflicts, organize_evidence_by_dimension
        organization_started = time.monotonic()
        organized_evidence = organize_evidence_by_dimension(citations)
        if len(organized_evidence.get("papers", {})) >= 2:
            from app.ai.rag.admission import admit_citations
            from app.services.evidence_admission_runtime import run_admitted_call
            attempt_id = await admit_citations(user_id, collection, citations)
            relationships = await run_admitted_call(
                attempt_id,
                lambda: asyncio.to_thread(identify_consensus_and_conflicts, organized_evidence, service.llm),
                timeout=settings.EVIDENCE_MODEL_WAIT_SECONDS,
            )
        else:
            relationships = {"consensus": [], "divergent": [], "conflict": []}
        evidence_matrix = build_evidence_matrix(organized_evidence, relationships)
        if metrics_store is not None:
            metrics_store.record_stage(stage="evidence_organization", duration_ms=(time.monotonic() - organization_started) * 1000)
    if not citations:
        fallback_reason = "no_retrieval_candidates" if not retrieval_candidates else "below_display_threshold"
        fallback_answer = await build_non_kb_fallback_answer(
            service,
            question,
            fallback_reason=fallback_reason,
            conversation_history=conversation_history,
        )
        return RAGQueryPlan(
            messages=[],
            citations=[],
            fallback_answer=fallback_answer,
            fallback_reason=fallback_reason,
            original_query=question,
            contextual_query=contextual_query,
            rewritten_queries=queries,
            retrieval_mode=settings.RAG_RETRIEVAL_MODE if settings.RAG_HYBRID_ENABLED else "dense",
        )

    kg_result = await retrieve_kg_context(
        contextual_query,
        user_id=user_id,
        team_value=team_value,
        role=role,
        query_type=query_type,
        kg_allowed_query_types=kg_allowed_query_types,
    )
    effective_kg_query_types = kg_allowed_query_types if kg_allowed_query_types is not None else settings.RAG_KG_ALLOWED_QUERY_TYPES
    kg_attempted = bool(
        role != "guest" and settings.RAG_KG_ENABLED and user_id is not None and team_value is not None
        and (not effective_kg_query_types or query_type in effective_kg_query_types)
    )
    if kg_result.relations:
        record_degradation("unverified_kg_sources_withheld")
    kg_citations: list[dict[str, str]] = []
    kg_context = format_kg_context(kg_citations)
    context = "\n\n".join(
        [
            f"[来源{index}] 文件：{citation.filename or '文本知识'}；切片：{citation.chunk_index}；分数：{citation.score}\n{citation.content}"
            for index, citation in enumerate(citations, start=1)
        ]
    )
    if kg_context:
        context = f"{context}\n\n{kg_context}"
    return RAGQueryPlan(
        messages=[
            {
                "role": "system",
                "content": (
                    service.system_prompt.format(context=context)
                    + "\n引用知识库内容时，请在对应陈述句末标注来源序号 [N]。"
                    "N 必须对应上方已提供的 [来源N]；不确定出处时不标注，禁止编造序号、页码或文件名。"
                ),
            },
            *(conversation_history or []),
            {"role": "user", "content": question},
        ],
        citations=citations,
        original_query=question,
        contextual_query=contextual_query,
        rewritten_queries=queries,
        retrieval_mode=settings.RAG_RETRIEVAL_MODE if settings.RAG_HYBRID_ENABLED else "dense",
        kg_attempted=kg_attempted,
        kg_used=bool(kg_citations),
        kg_hits=kg_result.entities if kg_citations else [],
        kg_citations=kg_citations,
        evidence_matrix=evidence_matrix,
    )
