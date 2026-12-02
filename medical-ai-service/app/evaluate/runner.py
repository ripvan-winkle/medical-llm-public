"""Evaluation runner for LLM, RAG, and Agent modes."""

from __future__ import annotations

import asyncio
import random
from time import monotonic
from typing import Any

from app.ai.agent.medical_agent import medical_agent
from app.ai.llm import get_llm
from app.ai.rag.rag_service import rag_service, rewrite_query
from app.ai.rag.rag_composer import partition_display_citations
from app.ai.rag.retrieval_trace import capture_trace
from app.core.config import settings
from app.evaluate.identity import EvaluationIdentity, load_evaluation_identity
from app.evaluate.metrics import compute_all_metrics_async, compute_v51_metrics
from app.evaluate.models import EvalQuestion, EvalResult


VALID_RUN_MODES = {"llm", "rag", "agent", "retrieval-only", "all"}
EVALUATION_ATTEMPT_TIMEOUT_SECONDS = 180.0


async def run_evaluation(
    questions: list[EvalQuestion],
    mode: str = "all",
    sample: int | None = None,
    category: str | None = None,
    *,
    concurrency: int = 3,
    seed: int = 20260525,
    kg_query_types: list[str] | None = None,
    excluded_source_datasets: list[str] | None = None,
    multi_doc_mode: bool = False,
    collection: str | None = None,
    identity: EvaluationIdentity | None = None,
) -> list[EvalResult]:
    """Run the offline evaluation loop."""
    selected_questions = _select_questions(questions, category=category, sample=sample, seed=seed)
    modes = _expand_modes(mode)
    semaphore = asyncio.Semaphore(max(1, concurrency))
    total = len(selected_questions) * len(modes)
    counter = 0
    results: list[EvalResult] = []
    identity = identity or (load_evaluation_identity() if "rag" in modes else None)

    async def evaluate_one(question: EvalQuestion, run_mode: str) -> EvalResult:
        nonlocal counter
        async with semaphore:
            counter += 1
            print(f"评估中... [{counter}/{total}] {run_mode} {question.category}: {question.question[:48]}")
            result = await _run_single(
                question,
                run_mode,
                kg_query_types=kg_query_types,
                excluded_source_datasets=excluded_source_datasets,
                multi_doc_mode=multi_doc_mode,
                collection=collection,
                identity=identity,
            )
            try:
                if result.mode == "retrieval-only":
                    result.metrics = compute_v51_metrics(result)
                else:
                    result.metrics = await compute_all_metrics_async(result)
            except Exception as exc:
                result.error = _merge_error(result.error, f"metrics: {exc}")
            return result

    tasks = [evaluate_one(question, run_mode) for question in selected_questions for run_mode in modes]
    for task in asyncio.as_completed(tasks):
        results.append(await task)

    return sorted(results, key=lambda item: (item.question.id, item.mode))


def _select_questions(
    questions: list[EvalQuestion],
    *,
    category: str | None,
    sample: int | None,
    seed: int,
) -> list[EvalQuestion]:
    selected = [question for question in questions if category is None or question.category == category]
    if sample is not None and sample > 0 and sample < len(selected):
        rng = random.Random(seed)
        selected = rng.sample(selected, sample)
    return selected


def _expand_modes(mode: str) -> list[str]:
    if mode not in VALID_RUN_MODES:
        raise ValueError(f"mode must be one of {sorted(VALID_RUN_MODES)}")
    if mode == "all":
        return ["llm", "rag", "agent"]
    return [mode]


async def _run_single(
    question: EvalQuestion,
    mode: str,
    *,
    kg_query_types: list[str] | None = None,
    excluded_source_datasets: list[str] | None = None,
    multi_doc_mode: bool = False,
    collection: str | None = None,
    identity: EvaluationIdentity | None = None,
) -> EvalResult:
    for attempt in range(1, 4):
        try:
            if mode == "llm":
                operation = _run_llm(question)
            elif mode == "rag":
                operation = _run_rag(
                    question,
                    kg_query_types=kg_query_types,
                    excluded_source_datasets=excluded_source_datasets,
                    multi_doc_mode=multi_doc_mode,
                    collection=collection,
                    identity=identity,
                )
            elif mode == "retrieval-only":
                operation = _run_retrieval_only(
                    question,
                    excluded_source_datasets=excluded_source_datasets,
                    collection=collection,
                    identity=identity,
                )
            elif mode == "agent":
                operation = _run_agent(question)
            else:
                raise ValueError(f"unsupported mode: {mode}")
            return await asyncio.wait_for(operation, timeout=EVALUATION_ATTEMPT_TIMEOUT_SECONDS)
        except Exception as exc:
            if attempt == 3:
                return EvalResult(question=question, mode=mode, answer="", error=_machine_readable_error(exc))
            await asyncio.sleep([1, 3, 5][attempt - 1])
    return EvalResult(question=question, mode=mode, answer="", error="unknown evaluation error")


async def _run_retrieval_only(
    question: EvalQuestion,
    *,
    excluded_source_datasets: list[str] | None = None,
    collection: str | None = None,
    identity: EvaluationIdentity | None = None,
) -> EvalResult:
    """Run retrieval and filtering without invoking answer generation."""
    evaluation_identity = identity or load_evaluation_identity()
    started = monotonic()
    rewritten_queries = rewrite_query(
        question.question,
        mode=settings.RAG_QUERY_REWRITE_MODE,
        enabled=settings.RAG_QUERY_REWRITE_ENABLED,
        llm=rag_service.llm if settings.RAG_QUERY_REWRITE_MODE in {"full", "cross_lingual"} else None,
    )
    with capture_trace() as retrieval_summary:
        citations = []
        for query in rewritten_queries:
            citations.extend(
                await rag_service.retrieve(
                    query,
                    user_id=evaluation_identity.user_id,
                    team_value=evaluation_identity.team_value,
                    role=evaluation_identity.role,
                    excluded_source_datasets=excluded_source_datasets,
                    collection=collection,
                )
            )
    deduped: list[Any] = []
    seen: set[str] = set()
    for citation in citations:
        key = citation.vector_id or citation.content
        if key not in seen:
            seen.add(key)
            deduped.append(citation)
    citations = deduped[: settings.RAG_TOP_K]
    candidates = [citation.to_dict() for citation in citations]
    display_citations, _hidden = partition_display_citations(
        citations,
        min_score=settings.display_min_score_for(multi_doc_mode=False),
    )
    retrieval_summary["selected_count"] = len(display_citations)
    retrieval_summary["fallback_reason"] = (
        None
        if display_citations
        else "no_retrieval_candidates" if not candidates else "below_display_threshold"
    )
    retrieval_summary["total_ms"] = (monotonic() - started) * 1000
    return EvalResult(
        question=question,
        mode="retrieval-only",
        answer="",
        citations=[citation.to_dict() for citation in display_citations],
        retrieved_contexts=[citation.content for citation in display_citations if citation.content],
        used_knowledge_base=bool(display_citations),
        fallback_reason=retrieval_summary["fallback_reason"],
        trace={
            "retrieval_summary": retrieval_summary,
            "retrieval_candidates": candidates,
            "rewritten_queries": rewritten_queries,
            "generation_llm_calls": 0,
        },
    )


async def _run_llm(question: EvalQuestion) -> EvalResult:
    messages = [
        {
            "role": "system",
            "content": "你是一个专业的医疗AI助手，请提供健康科普和就医沟通建议，不替代医生诊断、处方或调整用药。",
        },
        {"role": "user", "content": question.question},
    ]
    answer = await get_llm().achat(messages)
    return EvalResult(question=question, mode="llm", answer=answer)


async def _run_rag(
    question: EvalQuestion,
    *,
    kg_query_types: list[str] | None = None,
    excluded_source_datasets: list[str] | None = None,
    multi_doc_mode: bool = False,
    collection: str | None = None,
    identity: EvaluationIdentity | None = None,
) -> EvalResult:
    evaluation_identity = identity or load_evaluation_identity()
    answer = await rag_service.query(
        question.question,
        query_type=question.query_type,
        kg_allowed_query_types=kg_query_types,
        excluded_source_datasets=excluded_source_datasets,
        collection=collection,
        multi_doc_mode=multi_doc_mode,
        user_id=evaluation_identity.user_id,
        team_value=evaluation_identity.team_value,
        role=evaluation_identity.role,
    )
    return EvalResult(
        question=question,
        mode="rag",
        answer=answer.answer,
        citations=answer.citation_dicts(),
        retrieved_contexts=[citation.content for citation in answer.citations if citation.content],
        used_knowledge_base=answer.used_knowledge_base,
        fallback_reason=answer.fallback_reason,
        trace={
            "original_query": answer.original_query,
            "contextual_query": answer.contextual_query,
            "rewritten_queries": answer.rewritten_queries,
            "retrieval_mode": answer.retrieval_mode,
            "kg_attempted": answer.kg_attempted,
            "kg_used": answer.kg_used,
            "kg_hits": answer.kg_hits,
            "kg_citations": answer.kg_citations,
            "retrieval_summary": answer.retrieval_summary,
        },
    )


async def _run_agent(question: EvalQuestion) -> EvalResult:
    answer = await medical_agent.run(question.question)
    citations = answer.citation_dicts()
    return EvalResult(
        question=question,
        mode="agent",
        answer=answer.answer,
        citations=citations,
        retrieved_contexts=[citation.get("content", "") for citation in citations if citation.get("content")],
    )


def _merge_error(existing: str | None, new: str) -> str:
    return f"{existing}; {new}" if existing else new


def _machine_readable_error(exc: Exception) -> str:
    if isinstance(exc, TimeoutError) or isinstance(exc, asyncio.TimeoutError):
        category = "provider_timeout"
    elif isinstance(exc, ConnectionError):
        category = "provider_network_error"
    else:
        category = "evaluation_error"
    detail = str(exc).strip() or exc.__class__.__name__
    return f"{category}: {detail}"
