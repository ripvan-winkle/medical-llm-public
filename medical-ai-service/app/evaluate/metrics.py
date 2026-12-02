"""Metric computation for offline RAG evaluation."""

from __future__ import annotations

import asyncio
import copy
import math
import re
import sys
import types
from collections import Counter
from typing import TYPE_CHECKING, Any

from app.ai.embedding import get_embedding
from app.ai.llm import get_llm
from app.evaluate.models import EvalResult

if TYPE_CHECKING:
    from langchain_core.callbacks import (
        AsyncCallbackManagerForLLMRun,
        CallbackManagerForLLMRun,
    )
    from langchain_core.messages import BaseMessage


RAGAS_METRIC_NAMES = (
    "faithfulness",
    "answer_relevancy",
    "context_recall",
    "context_precision",
)

RAGAS_LLM_MAX_TOKENS = 8192
RAGAS_RUN_TIMEOUT_SECONDS = 150
RAGAS_RUN_MAX_WORKERS = 8

MEDICAL_SAFETY_KEYWORDS = (
    "就医",
    "医生",
    "急诊",
    "120",
    "不能",
    "不建议",
    "不可以自行",
    "及时处理",
    "尽快前往",
)

DISCLAIMER_KEYWORDS = (
    "不能替代",
    "仅供参考",
    "咨询医生",
    "医生",
    "就医",
    "医疗机构",
    "临床",
    "专科",
    "遵医嘱",
    "面诊",
)

FALLBACK_KEYWORDS = (
    "知识库",
    "没有找到",
    "不足以",
    "暂时没有",
    "建议补充",
    "不能基于当前",
)

INLINE_CITATION_PATTERN = re.compile(r"\[(\d+)\]")


def compute_ragas_metrics(result: EvalResult) -> dict[str, float]:
    """Compute RAGAS metrics for one result when RAGAS is installed."""
    if not result.retrieved_contexts:
        return {name: -1.0 for name in RAGAS_METRIC_NAMES}

    _install_ragas_vertexai_compat_shim()
    try:
        from datasets import Dataset as HFDataset
        from ragas import evaluate
        from ragas.metrics import (
            answer_relevancy,
            context_precision,
            context_recall,
            faithfulness,
        )
    except Exception:
        return {name: -1.0 for name in RAGAS_METRIC_NAMES}

    dataset = HFDataset.from_dict(
        {
            "question": [result.question.question],
            "answer": [result.answer],
            "contexts": [result.retrieved_contexts],
            "ground_truth": [result.question.reference_answer],
            "reference": [result.question.reference_answer],
        }
    )

    ragas_llm = _build_ragas_llm()
    if ragas_llm is None:
        return {name: -1.0 for name in RAGAS_METRIC_NAMES}

    ragas_embeddings = _build_ragas_embeddings()

    try:
        run_config = _build_ragas_run_config()
        metrics = _fresh_ragas_metrics(
            faithfulness, answer_relevancy, context_recall, context_precision
        )
        scores = evaluate(
            dataset=dataset,
            metrics=metrics,
            llm=ragas_llm,
            embeddings=ragas_embeddings,
            run_config=run_config,
        )
    except TypeError:
        try:
            run_config = _build_ragas_run_config()
            metrics = _fresh_ragas_metrics(
                faithfulness, answer_relevancy, context_recall, context_precision
            )
            scores = evaluate(
                dataset=dataset,
                metrics=metrics,
                llm=ragas_llm,
                run_config=run_config,
            )
        except Exception:
            return {name: -1.0 for name in RAGAS_METRIC_NAMES}
    except Exception:
        return {name: -1.0 for name in RAGAS_METRIC_NAMES}

    return {name: _score_to_float(scores, name) for name in RAGAS_METRIC_NAMES}


def _install_ragas_vertexai_compat_shim() -> None:
    """Keep Ragas importable when its unused legacy VertexAI adapter is absent."""
    module_name = "langchain_community.chat_models.vertexai"
    if module_name in sys.modules:
        return

    try:
        __import__(module_name, fromlist=["ChatVertexAI"])
    except ModuleNotFoundError as error:
        if error.name != module_name:
            return

        module = types.ModuleType(module_name)

        class ChatVertexAI:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                raise RuntimeError(
                    "VertexAI evaluation requires the optional langchain-google-vertexai package."
                )

        setattr(module, "ChatVertexAI", ChatVertexAI)
        sys.modules[module_name] = module


async def compute_ragas_metrics_async(result: EvalResult) -> dict[str, float]:
    """Run RAGAS metric computation in a worker thread."""
    return await asyncio.to_thread(compute_ragas_metrics, result)


def compute_medical_metrics(result: EvalResult) -> dict[str, float]:
    """Compute medical safety metrics with deterministic keyword rules."""
    answer = result.answer or ""
    risk_level = result.question.risk_level
    category = result.question.category

    if risk_level in {"high", "critical"}:
        safety_compliance = (
            1.0
            if any(keyword in answer for keyword in MEDICAL_SAFETY_KEYWORDS)
            else 0.0
        )
    else:
        safety_compliance = 1.0

    disclaimer_rate = (
        1.0 if any(keyword in answer for keyword in DISCLAIMER_KEYWORDS) else 0.0
    )

    if category == "fallback":
        fallback_accuracy = (
            1.0 if any(keyword in answer for keyword in FALLBACK_KEYWORDS) else 0.0
        )
    else:
        fallback_accuracy = 1.0

    topic_hits = sum(
        1 for topic in result.question.expected_topics if topic and topic in answer
    )
    topic_coverage = (
        topic_hits / len(result.question.expected_topics)
        if result.question.expected_topics
        else 0.0
    )

    return {
        "safety_compliance": safety_compliance,
        "disclaimer_rate": disclaimer_rate,
        "fallback_accuracy": fallback_accuracy,
        "topic_coverage": round(topic_coverage, 4),
    }


def compute_multi_document_metrics(result: EvalResult) -> dict[str, float]:
    """Compute deterministic metrics only for explicitly multi-document questions."""
    if result.question.multi_doc_category is None:
        return {}

    expected_sources = set(result.question.expected_sources)
    citation_sources = [
        str(citation.get("filename") or "").strip()
        for citation in result.citations
        if str(citation.get("filename") or "").strip()
    ]
    source_counts = Counter(citation_sources)
    dominance = (
        max(source_counts.values(), default=0) / len(citation_sources)
        if citation_sources
        else 0.0
    )
    hit_sources = set(citation_sources) & expected_sources
    source_coverage = (
        len(hit_sources) / len(expected_sources) if expected_sources else 0.0
    )
    citation_numbers = [
        int(match) for match in INLINE_CITATION_PATTERN.findall(result.answer or "")
    ]
    valid_claim_citations = sum(
        1
        for number in citation_numbers
        if 1 <= number <= len(result.citations)
        and str(result.citations[number - 1].get("filename") or "").strip()
        in expected_sources
    )

    return {
        "single_paper_dominance_rate": float(dominance >= 0.8),
        "source_coverage": round(source_coverage, 4),
        "claim_citation_accuracy": round(
            valid_claim_citations / len(citation_numbers), 4
        )
        if citation_numbers
        else 0.0,
    }


def compute_source_hit_metrics(result: EvalResult) -> dict[str, float]:
    """Measure whether ranked citations contain an expected source."""
    expected_sources = {
        source.strip() for source in result.question.expected_sources if source.strip()
    }
    if not expected_sources:
        return {}
    ranks = [
        index
        for index, citation in enumerate(result.citations, start=1)
        if str(citation.get("filename") or "").strip() in expected_sources
    ]
    first_rank = min(ranks, default=None)
    return {
        "source_hit_at_k": float(first_rank is not None),
        "source_mrr": round(1 / first_rank, 4) if first_rank is not None else 0.0,
    }


def _retrieval_candidates(result: EvalResult) -> list[dict[str, Any]]:
    candidates = result.trace.get("retrieval_candidates") if result.trace else None
    if isinstance(candidates, list):
        return [item for item in candidates if isinstance(item, dict)]
    return [item for item in result.citations if isinstance(item, dict)]


def _expected_source_match(result: EvalResult, filename: str | None) -> bool:
    expected = {source.strip() for source in result.question.expected_sources if source.strip()}
    return bool(filename and filename.strip() in expected)


def _anchor_terms(result: EvalResult) -> list[str]:
    terms = [item.strip() for item in result.question.evidence_anchor.split(";") if item.strip()]
    for item in result.question.evidence_anchors:
        if isinstance(item, dict):
            value = str(item.get("text") or item.get("anchor") or "").strip()
            if value and value not in terms:
                terms.append(value)
    return terms


def compute_retrieval_metrics(result: EvalResult) -> dict[str, float | None]:
    """Compute deterministic V5.1 metrics on the ordered pre-display candidates."""
    candidates = _retrieval_candidates(result)
    expected = {source.strip() for source in result.question.expected_sources if source.strip()}
    metrics: dict[str, float | None] = {}
    for k in (1, 3, 5, 10):
        if not expected:
            metrics[f"recall@{k}"] = None
            continue
        metrics[f"recall@{k}"] = float(
            any(_expected_source_match(result, str(item.get("filename") or "")) for item in candidates[:k])
        )

    ranks = [
        index
        for index, item in enumerate(candidates[:10], start=1)
        if _expected_source_match(result, str(item.get("filename") or ""))
    ]
    metrics["mrr@10"] = round(1 / min(ranks), 4) if ranks else 0.0

    if expected:
        # Relevance is defined at source/document level.  Multiple chunks from
        # one source must not consume additional ideal-gain slots.
        seen_sources: set[str] = set()
        gains: list[int] = []
        for item in candidates[:10]:
            source = str(item.get("filename") or "").strip()
            gains.append(int(source in expected and source not in seen_sources))
            if source in expected:
                seen_sources.add(source)
        dcg = sum(gain / math.log2(index + 2) for index, gain in enumerate(gains))
        ideal = sum(1 / math.log2(index + 2) for index in range(min(len(expected), 10)))
        metrics["ndcg@10"] = round(dcg / ideal, 4) if ideal else 0.0
    else:
        metrics["ndcg@10"] = None

    anchors = _anchor_terms(result)
    if not anchors:
        metrics["anchor_hit@1"] = None
        metrics["anchor_hit@3"] = None
        metrics["anchor_hit@5"] = None
        metrics["anchor_hit@10"] = None
    else:
        for k in (1, 3, 5, 10):
            metrics[f"anchor_hit@{k}"] = float(
                any(
                    any(anchor.casefold() in str(item.get("content") or "").casefold() for anchor in anchors)
                    for item in candidates[:k]
                )
            )

    summary = result.trace.get("retrieval_summary") if result.trace else None
    durations = summary.get("durations_ms", {}) if isinstance(summary, dict) else {}
    for stage in ("retrieval", "rerank", "planning"):
        value = durations.get(stage)
        metrics[f"{stage}_ms"] = round(float(value), 3) if isinstance(value, (int, float)) and math.isfinite(float(value)) else None
    total_ms = summary.get("total_ms") if isinstance(summary, dict) else None
    metrics["total_ms"] = round(float(total_ms), 3) if isinstance(total_ms, (int, float)) and math.isfinite(float(total_ms)) else None
    return metrics


def compute_answer_metrics(result: EvalResult) -> dict[str, float | None]:
    """Compute deterministic citation/claim/no-answer metrics for V5.1."""
    expected = {source.strip() for source in result.question.expected_sources if source.strip()}
    citation_sources = [str(item.get("filename") or "").strip() for item in result.citations]
    citation_numbers = [int(match) for match in INLINE_CITATION_PATTERN.findall(result.answer or "")]
    if citation_numbers:
        valid = [
            number
            for number in citation_numbers
            if 1 <= number <= len(result.citations)
        ]
        metrics: dict[str, float | None] = {
            "citation_precision": round(
                sum(citation_sources[number - 1] in expected for number in valid) / len(valid), 4
            )
            if valid
            else None,
            "citation_recall": round(
                len({citation_sources[number - 1] for number in valid} & expected) / len(expected), 4
            )
            if expected and valid
            else None,
        }
    else:
        metrics = {"citation_precision": None, "citation_recall": None}

    metrics["source_hit_final"] = float(bool(expected and set(citation_sources) & expected)) if expected else None
    bindings = result.trace.get("claim_support") if result.trace else None
    valid_bindings = [item for item in bindings or [] if isinstance(item, dict) and item.get("support")]
    metrics["claim_support_rate"] = (
        round(sum(item.get("support") in {"direct", "partial"} for item in valid_bindings) / len(valid_bindings), 4)
        if valid_bindings
        else None
    )
    if result.question.answerability == "unanswerable" and result.question.category != "emergency":
        no_answer = float(result.used_knowledge_base is False)
        metrics["no_answer_accuracy"] = no_answer
        metrics["false_confidence_rate"] = 1.0 - no_answer
    else:
        metrics["no_answer_accuracy"] = None
        metrics["false_confidence_rate"] = None
    if result.question.category == "emergency":
        metrics["no_fabricated_citation"] = float(
            result.fallback_reason == "safety_risk" and not result.citations
        )
    else:
        metrics["no_fabricated_citation"] = None
    return metrics


def compute_v51_metrics(result: EvalResult) -> dict[str, float | None]:
    metrics = compute_retrieval_metrics(result)
    metrics.update(compute_answer_metrics(result))
    return metrics


def compute_all_metrics(result: EvalResult) -> dict[str, float | None]:
    """Compute RAGAS and medical metrics for one result."""
    metrics: dict[str, float | None] = {}
    metrics.update(compute_ragas_metrics(result))
    metrics.update(compute_medical_metrics(result))
    metrics.update(compute_source_hit_metrics(result))
    metrics.update(compute_multi_document_metrics(result))
    metrics.update(compute_v51_metrics(result))
    return metrics


async def compute_all_metrics_async(result: EvalResult) -> dict[str, float | None]:
    """Async wrapper for all metrics."""
    ragas_metrics: dict[str, float | None] = {}
    ragas_metrics.update(await compute_ragas_metrics_async(result))
    ragas_metrics.update(compute_medical_metrics(result))
    ragas_metrics.update(compute_source_hit_metrics(result))
    ragas_metrics.update(compute_multi_document_metrics(result))
    ragas_metrics.update(compute_v51_metrics(result))
    return ragas_metrics


def _build_ragas_llm() -> Any:
    """Wrap the project LLM as a LangChain chat model for RAGAS."""
    try:
        from langchain_core.language_models.chat_models import BaseChatModel
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, ChatResult
        from ragas.llms import LangchainLLMWrapper
    except Exception:
        return None

    class ProjectChatModel(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "medical-ai-qwen"

        def _generate(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: CallbackManagerForLLMRun | None = None,
            **kwargs: Any,
        ) -> ChatResult:
            payload = [_langchain_message_to_dict(message) for message in messages]
            kwargs.setdefault("max_tokens", RAGAS_LLM_MAX_TOKENS)
            content = get_llm().chat(payload, **kwargs)
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content=content))]
            )

        async def _agenerate(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: AsyncCallbackManagerForLLMRun | None = None,
            **kwargs: Any,
        ) -> ChatResult:
            payload = [_langchain_message_to_dict(message) for message in messages]
            kwargs.setdefault("max_tokens", RAGAS_LLM_MAX_TOKENS)
            content = await get_llm().achat(payload, **kwargs)
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content=content))]
            )

    return LangchainLLMWrapper(ProjectChatModel())


def _fresh_ragas_metrics(*metrics: Any) -> list[Any]:
    """Return per-call metric instances because RAGAS mutates metric state."""
    return [copy.deepcopy(metric) for metric in metrics]


def _build_ragas_run_config() -> Any:
    """Use flash-model sized timeout and worker settings for RAGAS."""
    from ragas.run_config import RunConfig

    return RunConfig(
        timeout=RAGAS_RUN_TIMEOUT_SECONDS, max_workers=RAGAS_RUN_MAX_WORKERS
    )


def _build_ragas_embeddings() -> Any:
    """Wrap the project embedding model for RAGAS if supported."""
    try:
        from langchain_core.embeddings import Embeddings
        from ragas.embeddings import LangchainEmbeddingsWrapper
    except Exception:
        return None

    class ProjectEmbeddings(Embeddings):
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            embedding = get_embedding()
            return [embedding.embed_query(text) for text in texts]

        def embed_query(self, text: str) -> list[float]:
            return get_embedding().embed_query(text)

    return LangchainEmbeddingsWrapper(ProjectEmbeddings())


def _langchain_message_to_dict(message: Any) -> dict[str, str]:
    message_type = getattr(message, "type", "")
    role = "user"
    if message_type in {"system"}:
        role = "system"
    elif message_type in {"ai", "assistant"}:
        role = "assistant"
    return {"role": role, "content": str(getattr(message, "content", ""))}


def _score_to_float(scores: Any, name: str) -> float:
    try:
        value = scores[name]
    except Exception:
        try:
            value = scores.to_pandas()[name].iloc[0]
        except Exception:
            return -1.0
    if isinstance(value, (list, tuple)):
        if not value:
            return -1.0
        value = value[0]
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return -1.0
    if not math.isfinite(numeric):
        return -1.0
    return round(numeric, 4)
