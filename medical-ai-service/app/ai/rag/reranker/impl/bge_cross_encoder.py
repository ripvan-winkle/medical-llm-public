from __future__ import annotations

from typing import Any

from app.ai.core.base_reranker import BaseReranker
from app.core.config import settings


class BGECrossEncoderReranker(BaseReranker):
    def __init__(self, model_name: str | None = None, device: str | None = None, max_length: int | None = None):
        from sentence_transformers import CrossEncoder

        if model_name is not None and device is None and max_length is None:
            self.model = CrossEncoder(model_name)
            return
        self.model = CrossEncoder(
            model_name or settings.RERANKER_MODEL,
            device=device or settings.RERANKER_DEVICE,
            max_length=max_length or settings.RERANKER_MAX_LENGTH,
        )

    def rerank(self, query: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not documents:
            return []
        scores = self.model.predict([(query, doc.get("content") or "") for doc in documents])
        ranked = [{**doc, "rerank_score": float(score)} for doc, score in zip(documents, scores)]
        return sorted(ranked, key=lambda item: item["rerank_score"], reverse=True)
