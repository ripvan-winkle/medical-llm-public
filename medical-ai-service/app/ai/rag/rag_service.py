"""Compatibility facade for RAG service imports."""

from __future__ import annotations

import re

from app.ai.llm import get_llm
from app.ai.embedding import get_embedding
from app.ai.prompts import load_prompt
from app.ai.kg.kg_retriever import kg_retriever
from app.ai.rag.rag_composer import (
    dedupe_kg_relations as dedupe_kg_relations,
    enrich_citations as enrich_citations,
    extract_snippet as extract_snippet,
    format_kg_context as format_kg_context,
    partition_display_citations as partition_display_citations,
    sanitize_inline_citations as sanitize_inline_citations,
)
from app.ai.rag.query_rewriter import rewrite_query as rewrite_query
from app.ai.rag.rag_retriever import (
    build_contextual_query,
    build_query_plan,
    call_async_with_optional_excluded_source_datasets as call_async_with_optional_excluded_source_datasets,
    call_sync_with_optional_excluded_source_datasets as call_sync_with_optional_excluded_source_datasets,
    dense_search,
    doc_matches_excluded_source_datasets as doc_matches_excluded_source_datasets,
    filter_docs_by_collection as filter_docs_by_collection,
    hybrid_search,
    retrieve,
)
from app.ai.rag.rag_runner import query, stream_query
from app.ai.rag.rag_types import (
    RAGAnswer as RAGAnswer,
    RAGCitation as RAGCitation,
    RAGQueryPlan as RAGQueryPlan,
)
from app.ai.rag.reranker import get_reranker
from app.ai.rag.safety import check_semantic_safety
from app.ai.vector_store import get_vector_store
from app.ai.vector_store.vector_store_factory import VectorStoreFactory
from app.core.config import settings


_build_contextual_query = build_contextual_query


def _dedupe_citations(citations: list[RAGCitation]) -> list[RAGCitation]:
    seen: set[str] = set()
    deduped: list[RAGCitation] = []
    for citation in citations:
        key = citation.vector_id or citation.content
        if key not in seen:
            seen.add(key)
            deduped.append(citation)
    return deduped


class RAGService:
    def __init__(self) -> None:
        self.system_prompt = load_prompt("rag_main")
        self.non_kb_fallback_system_prompt = load_prompt("non_kb_fallback")

    @property
    def llm(self):
        return get_llm()

    @property
    def vector_store(self):
        return get_vector_store()

    def vector_store_for(self, collection: str | None = None):
        if not collection or collection == settings.MILVUS_COLLECTION_NAME:
            return self.vector_store
        match = re.fullmatch(r"workspace-([0-9]+)", collection)
        physical_collection = f"{settings.MILVUS_WORKSPACE_PREFIX}{match.group(1)}" if match else collection
        return VectorStoreFactory.create_vector_store("milvus", physical_collection, get_embedding())

    def add_document(self, content: str, metadata: dict | None = None) -> str:
        return self.vector_store.add_documents([{"content": content, "metadata": metadata or {}}])[0]

    def add_documents(self, documents: list[dict]) -> list[str]:
        return self.vector_store.add_documents(documents)

    def legacy_documents_for(self, collection: str | None, user_id: int | None) -> list[dict]:
        if not collection or not re.fullmatch(r"workspace-[0-9]+", collection) or user_id is None:
            return []
        from app.db.session import SessionLocal
        from app.services.legacy_index_service import verified_legacy_documents
        with SessionLocal() as db:
            return verified_legacy_documents(db, user_id, collection, lambda: self.vector_store)

    def filter_scoped_documents(self, collection: str | None, user_id: int | None, hits: list[dict]) -> list[dict]:
        if user_id is None:
            return hits
        from app.db.session import SessionLocal
        with SessionLocal() as db:
            if collection and re.fullmatch(r"workspace-[0-9]+", collection):
                from app.services.legacy_index_service import verified_scoped_hits
                return verified_scoped_hits(db, user_id, collection, hits)
            from app.services.retrieval_access_service import verified_collection_hits
            return verified_collection_hits(db, user_id, collection, hits)

    async def _build_non_kb_fallback_answer(self, question: str) -> str:
        from app.ai.rag.rag_composer import build_non_kb_fallback_answer
        return await build_non_kb_fallback_answer(self, question, safety_checker=check_semantic_safety)

    def _dense_search(self, *args, **kwargs):
        return dense_search(self, *args, **kwargs)

    async def _hybrid_search(self, *args, **kwargs):
        return await hybrid_search(self, *args, **kwargs)

    async def retrieve(self, *args, **kwargs):
        from app.ai.rag import rag_retriever
        rag_retriever.get_reranker = get_reranker
        return await retrieve(self, *args, **kwargs)

    _dedupe_citations = staticmethod(_dedupe_citations)

    async def build_query_plan(self, *args, **kwargs):
        from app.ai.rag import rag_retriever
        rag_retriever.kg_retriever = kg_retriever
        rag_retriever.get_reranker = get_reranker
        plan = await build_query_plan(self, *args, **kwargs)
        from app.ai.rag.plan_integrity import seal_plan
        seal_plan(plan, kwargs.get("user_id"), kwargs.get("collection"))
        return plan

    async def stream_query(self, *args, **kwargs):
        stream = stream_query(self, *args, **kwargs)
        try:
            async for chunk in stream:
                yield chunk
        finally:
            await stream.aclose()

    async def query(self, *args, **kwargs):
        return await query(self, *args, **kwargs)


rag_service = RAGService()
