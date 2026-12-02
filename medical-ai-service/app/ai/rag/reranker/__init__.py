from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.ai.rag.retrieval_trace import record_degradation

from app.ai.core.base_reranker import BaseReranker
from app.ai.rag.reranker.impl.bge_cross_encoder import BGECrossEncoderReranker
from app.ai.rag.reranker.impl.keyword import KeywordReranker
from app.ai.rag.reranker.reranker_factory import RerankerFactory
from app.core.config import settings

CrossEncoderReranker = BGECrossEncoderReranker


class _FallbackKeywordReranker(KeywordReranker):
    def rerank(self, query: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Record on use so a cached fallback retains provenance in every request.
        record_degradation("reranker_to_keyword")
        return super().rerank(query, documents)


@lru_cache(maxsize=1)
def get_reranker() -> BaseReranker:
    if not settings.RAG_RERANKER_ENABLED:
        return KeywordReranker()
    try:
        return RerankerFactory.create_reranker(settings.RERANKER_PROVIDER)
    except Exception:
        return _FallbackKeywordReranker()


__all__ = [
    "BaseReranker",
    "BGECrossEncoderReranker",
    "CrossEncoderReranker",
    "KeywordReranker",
    "RerankerFactory",
    "get_reranker",
]
