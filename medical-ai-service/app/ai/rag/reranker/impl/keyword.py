from __future__ import annotations

from typing import Any

from app.ai.core.base_reranker import BaseReranker


class KeywordReranker(BaseReranker):
    def rerank(self, query: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        query_terms = {term for term in query.lower().split() if term}
        if not query_terms:
            return documents
        ranked = []
        for doc in documents:
            content = (doc.get("content") or "").lower()
            keyword_hits = sum(1 for term in query_terms if term in content)
            rerank_score = float(doc.get("score") or 0) + keyword_hits * 0.05
            ranked.append({**doc, "rerank_score": rerank_score})
        return sorted(ranked, key=lambda item: item["rerank_score"], reverse=True)
