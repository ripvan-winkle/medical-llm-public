"""Hybrid dense+sparse retrieval helpers for RAG."""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.config import settings

try:
    import jieba
except ImportError:  # pragma: no cover - dependency is declared in requirements
    jieba = None

try:
    from rank_bm25 import BM25Okapi
except ImportError:  # pragma: no cover - exercised only when dependency is absent locally
    BM25Okapi = None


_GLOBAL_SEARCHER: "HybridSearcher | None" = None
_GLOBAL_SEARCHER_KEY: str | None = None
_INDEX_LOCK = asyncio.Lock()


_JIEBA_LOADED = False
_TOKEN_PATTERN = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)


def _ensure_jieba_loaded() -> None:
    global _JIEBA_LOADED
    if _JIEBA_LOADED or jieba is None:
        return
    dict_path = Path(__file__).with_name("medical_dict.txt")
    if dict_path.exists():
        # jieba only closes the user dictionary file when callers pass a file-like object.
        # Passing a path string leaks the internal open() handle and triggers ResourceWarning.
        with dict_path.open("rb") as dict_file:
            jieba.load_userdict(dict_file)
    from app.ai.rag.medical_terms import JIEBA_MEDICAL_TERMS

    for term in JIEBA_MEDICAL_TERMS:
        jieba.add_word(term, freq=100000, tag="n")
    _JIEBA_LOADED = True


def _fallback_medical_tokenize(text: str) -> list[str]:
    # Only used when jieba is missing from an environment despite being declared.
    from app.ai.rag.medical_terms import JIEBA_MEDICAL_TERMS

    terms = sorted(JIEBA_MEDICAL_TERMS, key=len, reverse=True)
    lowered = text.lower()
    tokens: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char.isspace():
            index += 1
            continue

        matched = ""
        for term in terms:
            if lowered.startswith(term.lower(), index):
                matched = text[index:index + len(term)]
                break
        if matched:
            tokens.append(matched.lower())
            index += len(matched)
            continue

        if char.isascii():
            end = index + 1
            while end < len(text) and text[end].isascii() and not text[end].isspace():
                end += 1
            token = _clean_token(text[index:end])
            if token:
                tokens.append(token)
            index = end
            continue

        tokens.append(char)
        index += 1
    return tokens


def _clean_token(token: str) -> str:
    token = (token or "").strip()
    if not token or not _TOKEN_PATTERN.search(token):
        return ""
    return token.lower()


def _tokenize(text: str) -> list[str]:
    """Tokenize medical text, using jieba for Chinese and whitespace for ASCII."""
    text = (text or "").strip()
    if not text:
        return []

    if not _has_chinese(text):
        return [_clean_token(part) for part in text.split() if _clean_token(part)]

    _ensure_jieba_loaded()
    if jieba is None:
        return _fallback_medical_tokenize(text)

    return [token for token in (_clean_token(part) for part in jieba.cut(text)) if token]


class _FallbackBM25:
    """Small BM25 implementation used only if rank-bm25 is unavailable."""

    def __init__(self, corpus: list[list[str]]):
        self.corpus = corpus
        self.doc_count = len(corpus)
        self.avgdl = sum(len(doc) for doc in corpus) / self.doc_count if self.doc_count else 0
        self.doc_freq: Counter[str] = Counter()
        self.term_freqs = [Counter(doc) for doc in corpus]
        for doc in corpus:
            self.doc_freq.update(set(doc))

    def get_scores(self, query_tokens: list[str]) -> list[float]:
        if not self.doc_count:
            return []
        k1 = 1.5
        b = 0.75
        scores: list[float] = []
        for doc, term_freq in zip(self.corpus, self.term_freqs):
            score = 0.0
            doc_len = len(doc) or 1
            for token in query_tokens:
                freq = term_freq.get(token, 0)
                if not freq:
                    continue
                idf = math.log(1 + (self.doc_count - self.doc_freq[token] + 0.5) / (self.doc_freq[token] + 0.5))
                denom = freq + k1 * (1 - b + b * doc_len / (self.avgdl or 1))
                score += idf * freq * (k1 + 1) / denom
            scores.append(score)
        return scores


class HybridSearcher:
    """In-memory BM25 sparse index over vector-store documents."""

    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []
        self.bm25: Any | None = None
        self.is_built = False

    def build_index(self, documents: list[dict[str, Any]]) -> None:
        usable_docs = [doc for doc in documents if (doc.get("content") or "").strip()]
        tokenized_corpus = [_tokenize(doc["content"]) for doc in usable_docs]
        tokenized_corpus = [tokens for tokens in tokenized_corpus if tokens]
        if not usable_docs or not tokenized_corpus:
            self.documents = []
            self.bm25 = None
            self.is_built = False
            return

        self.documents = usable_docs
        bm25_class = BM25Okapi or _FallbackBM25
        self.bm25 = bm25_class([_tokenize(doc["content"]) for doc in usable_docs])
        self.is_built = True

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        if not self.is_built or self.bm25 is None:
            return []
        query_tokens = _tokenize(query)
        stripped_query = (query or "").strip().lower()
        if stripped_query and stripped_query not in query_tokens:
            query_tokens.append(stripped_query)
        if not query_tokens:
            return []

        scores = list(self.bm25.get_scores(query_tokens))
        max_score = max(scores) if scores else 0
        if max_score <= 0:
            scores = [
                float(len(set(query_tokens) & set(_tokenize(doc.get("content") or ""))))
                for doc in self.documents
            ]
            max_score = max(scores) if scores else 0
        if max_score <= 0:
            return []

        ranked = []
        for doc, score in zip(self.documents, scores):
            if score <= 0:
                continue
            normalized = float(score) / float(max_score)
            metadata = {**(doc.get("metadata") or {}), "retrieval_source": "sparse"}
            ranked.append({**doc, "score": normalized, "metadata": metadata})
        ranked.sort(key=lambda item: item.get("score", 0), reverse=True)
        return ranked[:top_k]


def _dedupe_key(document: dict[str, Any]) -> str:
    content = document.get("content") or ""
    if content:
        return "content:" + hashlib.sha256(content.encode("utf-8")).hexdigest()
    vector_id = document.get("id") or (document.get("metadata") or {}).get("vector_id")
    return f"id:{vector_id}"


def rrf_fuse(
    dense_docs: list[dict[str, Any]],
    sparse_docs: list[dict[str, Any]],
    *,
    top_k: int = 5,
    rrf_k: int = 60,
    dense_weight: float | None = None,
    sparse_weight: float | None = None,
) -> list[dict[str, Any]]:
    dense_weight = settings.RAG_DENSE_WEIGHT if dense_weight is None else dense_weight
    sparse_weight = settings.RAG_SPARSE_WEIGHT if sparse_weight is None else sparse_weight
    fused: dict[str, dict[str, Any]] = {}

    for source_name, docs, weight in (
        ("dense", dense_docs, dense_weight),
        ("sparse", sparse_docs, sparse_weight),
    ):
        for rank, doc in enumerate(docs, start=1):
            key = _dedupe_key(doc)
            contribution = weight / (rrf_k + rank)
            if key not in fused:
                metadata = {**(doc.get("metadata") or {})}
                metadata["retrieval_source"] = source_name
                metadata["source"] = source_name
                fused[key] = {**doc, "metadata": metadata, "score": 0.0, "rrf_score": 0.0}
            else:
                existing_source = fused[key].get("metadata", {}).get("retrieval_source")
                new_source = (
                    "hybrid" if existing_source and existing_source != source_name else source_name
                )
                fused[key]["metadata"]["retrieval_source"] = new_source
                fused[key]["metadata"]["source"] = new_source
            fused[key]["rrf_score"] += contribution
            fused[key]["score"] = max(float(fused[key].get("score") or 0), float(doc.get("score") or 0))

    results = sorted(fused.values(), key=lambda item: item.get("rrf_score", 0), reverse=True)
    return results[:top_k]


async def ensure_hybrid_index(vector_store: Any, *, limit: int = 10000) -> HybridSearcher:
    global _GLOBAL_SEARCHER, _GLOBAL_SEARCHER_KEY
    index_key = str(getattr(vector_store, "collection_name", id(vector_store)))
    if _GLOBAL_SEARCHER and _GLOBAL_SEARCHER.is_built and _GLOBAL_SEARCHER_KEY == index_key:
        return _GLOBAL_SEARCHER

    async with _INDEX_LOCK:
        if _GLOBAL_SEARCHER and _GLOBAL_SEARCHER.is_built and _GLOBAL_SEARCHER_KEY == index_key:
            return _GLOBAL_SEARCHER
        documents = vector_store.get_all_documents(limit=limit)
        count_documents = getattr(vector_store, "count_documents", None)
        entity_count = int(count_documents()) if callable(count_documents) else None
        if entity_count is not None and entity_count > limit:
            raise RuntimeError(
                f"BM25 index refused to truncate collection {index_key}: "
                f"{entity_count} entities exceed limit {limit}"
            )
        if entity_count is not None and len(documents) != entity_count:
            raise RuntimeError(
                f"BM25 index incomplete for collection {index_key}: "
                f"loaded {len(documents)} of {entity_count} entities"
            )
        searcher = HybridSearcher()
        searcher.build_index(documents)
        if entity_count is not None and len(searcher.documents) != entity_count:
            raise RuntimeError(
                f"BM25 index dropped documents for collection {index_key}: "
                f"indexed {len(searcher.documents)} of {entity_count} entities"
            )
        _GLOBAL_SEARCHER = searcher
        _GLOBAL_SEARCHER_KEY = index_key
        return searcher


def rebuild_hybrid_index(documents: list[dict[str, Any]] | None = None) -> HybridSearcher:
    global _GLOBAL_SEARCHER, _GLOBAL_SEARCHER_KEY
    searcher = HybridSearcher()
    searcher.build_index(documents or [])
    _GLOBAL_SEARCHER = searcher
    _GLOBAL_SEARCHER_KEY = None
    return searcher


tokenize = _tokenize


__all__ = ["HybridSearcher", "_tokenize", "tokenize", "ensure_hybrid_index", "rebuild_hybrid_index", "rrf_fuse"]
