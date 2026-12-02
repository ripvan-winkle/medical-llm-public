from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from app.ai.rag.rag_types import EvidenceMatrix, EvidenceMatrixEntry, RAGCitation

_HOMOGENEITY_THRESHOLD = 0.9


def should_degrade(organized_evidence: dict[str, Any]) -> tuple[bool, str | None]:
    papers = organized_evidence.get("papers", {})
    if len(papers) < 2:
        return True, "insufficient_papers"
    texts = [citation.snippet or citation.content for citations in papers.values() for citation in citations]
    if len(texts) >= 2 and all(SequenceMatcher(None, texts[0], text).ratio() >= _HOMOGENEITY_THRESHOLD for text in texts[1:]):
        return True, "homogeneous_sources"
    return False, None


def _citation_entry(citation: RAGCitation) -> dict[str, Any]:
    return {"filename": citation.filename, "page_start": citation.page_start, "page_end": citation.page_end, "section_label": citation.section_label, "snippet": citation.snippet or citation.content}


def _label_for_dimension(consensus_result: dict[str, Any], papers: list[str]) -> str | None:
    for label in ("consensus", "divergent", "conflict"):
        for item in consensus_result.get(label, []):
            if set(item.get("papers", [])) & set(papers):
                return label
    return None


def build_evidence_matrix(organized_evidence: dict[str, Any], consensus_result: dict[str, Any]) -> EvidenceMatrix:
    degraded, reason = should_degrade(organized_evidence)
    entries: list[EvidenceMatrixEntry] = []
    for dimension, citations in organized_evidence.get("dimensions", {}).items():
        papers = list(dict.fromkeys(citation.filename or f"document-{citation.document_id or 'unknown'}" for citation in citations))
        entries.append(EvidenceMatrixEntry(dimension=dimension, papers=papers, consensus_label=None if degraded else _label_for_dimension(consensus_result, papers), entries=[_citation_entry(citation) for citation in citations]))
    return EvidenceMatrix(entries=entries, papers_covered=list(organized_evidence.get("papers", {})), degraded=degraded, degraded_reason=reason)
