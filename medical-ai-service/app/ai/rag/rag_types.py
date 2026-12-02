from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.permission_service import trim_citation_metadata


@dataclass
class RAGCitation:
    content: str
    filename: str | None = None
    document_id: int | None = None
    chunk_index: int | None = None
    vector_id: str | None = None
    score: float | None = None
    rerank_score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    snippet: str | None = None
    match_score: float | None = None
    page_start: int | None = None
    page_end: int | None = None
    section_label: str | None = None

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> "RAGCitation":
        metadata = document.get("metadata") or {}
        return cls(
            content=document.get("content") or "",
            filename=metadata.get("filename"),
            document_id=metadata.get("document_id"),
            chunk_index=metadata.get("chunk_index"),
            vector_id=document.get("id") or metadata.get("vector_id"),
            score=document.get("score"),
            rerank_score=document.get("rerank_score"),
            metadata=metadata,
            page_start=metadata.get("page_start"),
            page_end=metadata.get("page_end"),
            section_label=metadata.get("section_label"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "filename": self.filename,
            "document_id": self.document_id,
            "chunk_index": self.chunk_index,
            "vector_id": None,
            "score": self.score,
            "rerank_score": self.rerank_score,
            "metadata": trim_citation_metadata(self.metadata),
            "snippet": self.snippet,
            "match_score": self.match_score,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section_label": self.section_label,
        }


@dataclass
class EvidenceMatrixEntry:
    dimension: str
    papers: list[str]
    consensus_label: str | None = None
    entries: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"dimension": self.dimension, "papers": self.papers, "consensus_label": self.consensus_label, "entries": self.entries}


@dataclass
class EvidenceMatrix:
    entries: list[EvidenceMatrixEntry] = field(default_factory=list)
    papers_covered: list[str] = field(default_factory=list)
    degraded: bool = False
    degraded_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"entries": [entry.to_dict() for entry in self.entries], "papers_covered": self.papers_covered, "degraded": self.degraded, "degraded_reason": self.degraded_reason}


@dataclass
class RAGAnswer:
    answer: str
    admission_lease: Any = field(default=None, repr=False, compare=False)
    citations: list[RAGCitation] = field(default_factory=list)
    used_knowledge_base: bool = False
    fallback_reason: str | None = None
    original_query: str | None = None
    contextual_query: str | None = None
    rewritten_queries: list[str] = field(default_factory=list)
    retrieval_mode: str | None = None
    kg_attempted: bool = False
    kg_used: bool = False
    kg_hits: list[dict[str, str]] = field(default_factory=list)
    kg_citations: list[dict[str, str]] = field(default_factory=list)
    evidence_matrix: EvidenceMatrix | None = None
    retrieval_summary: dict[str, Any] | None = None

    def citation_dicts(self) -> list[dict[str, Any]]:
        return [citation.to_dict() for citation in self.citations]


@dataclass
class RAGQueryPlan:
    messages: list[dict[str, str]]
    admission_user_id: int | None = None
    admission_collection: str | None = None
    admission_signature: str | None = None
    admission_lease: Any = field(default=None, repr=False, compare=False)
    citations: list[RAGCitation] = field(default_factory=list)
    fallback_answer: str | None = None
    fallback_reason: str | None = None
    original_query: str | None = None
    contextual_query: str | None = None
    rewritten_queries: list[str] = field(default_factory=list)
    retrieval_mode: str = "dense"
    kg_attempted: bool = False
    kg_used: bool = False
    kg_hits: list[dict[str, str]] = field(default_factory=list)
    kg_citations: list[dict[str, str]] = field(default_factory=list)
    evidence_matrix: EvidenceMatrix | None = None
    retrieval_summary: dict[str, Any] | None = None

    @property
    def used_knowledge_base(self) -> bool:
        return bool(self.citations)

    def citation_dicts(self) -> list[dict[str, Any]]:
        return [citation.to_dict() for citation in self.citations]
