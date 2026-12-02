from __future__ import annotations

from app.ai.core.base_reranker import BaseReranker
from app.ai.rag.reranker.impl.bge_cross_encoder import BGECrossEncoderReranker
from app.ai.rag.reranker.impl.keyword import KeywordReranker
from app.ai.rag.reranker.impl.qwen3_reranker import Qwen3Reranker


class RerankerFactory:
    @staticmethod
    def create_reranker(provider: str) -> BaseReranker:
        normalized = provider.lower()
        if normalized == "qwen3":
            return Qwen3Reranker()
        if normalized == "bge":
            return BGECrossEncoderReranker()
        if normalized == "keyword":
            return KeywordReranker()
        raise ValueError(f"不支持的重排模型提供商: {provider}")
