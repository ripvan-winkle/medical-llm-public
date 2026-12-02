from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from app.ai.llm import get_llm
from app.ai.rag.rag_types import RAGCitation

_ADJUDICATION_PHRASES = ("应采信", "更可信", "正确的是", "应该相信", "更准确")


def organize_evidence_by_dimension(citations: list[RAGCitation]) -> dict[str, Any]:
    papers: dict[str, list[RAGCitation]] = defaultdict(list)
    dimensions: dict[str, list[RAGCitation]] = defaultdict(list)
    for citation in citations:
        papers[citation.filename or f"document-{citation.document_id or 'unknown'}"].append(citation)
        label = (citation.section_label or "unclassified").strip().lower() or "unclassified"
        dimensions[label].append(citation)
    return {"papers": dict(papers), "dimensions": dict(dimensions)}


def _call_llm(llm: Any, prompt: str) -> str:
    if callable(llm):
        return str(llm(prompt))
    return str(llm.chat([{"role": "user", "content": prompt}]))


def _sources_for_papers(organized: dict[str, Any], filenames: list[str]) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    for filename in filenames:
        for citation in organized.get("papers", {}).get(filename, []):
            sources.append({"filename": filename, "page_start": citation.page_start, "page_end": citation.page_end})
    return sources


def _safe_summary(value: Any) -> str:
    summary = str(value or "不同论文的证据存在差异，请结合原始来源自行判断。")
    if any(phrase in summary for phrase in _ADJUDICATION_PHRASES):
        return "不同论文的证据存在差异，请结合原始来源自行判断。"
    return summary


def identify_consensus_and_conflicts(organized_evidence: dict[str, Any], llm: Any | None = None) -> dict[str, Any]:
    paper_names = list(organized_evidence.get("papers", {}))
    result: dict[str, list[dict[str, Any]]] = {"consensus": [], "divergent": [], "conflict": []}
    if len(paper_names) < 2:
        return result
    prompt = (
        "仅标注文献证据的 consensus、divergent 或 conflict；不得判断哪篇论文正确或应采信。"
        "输出 JSON，键为上述标签，值包含 summary 和 papers。\n"
        + json.dumps({name: [citation.content for citation in citations] for name, citations in organized_evidence["papers"].items()}, ensure_ascii=False)
    )
    try:
        payload = json.loads(_call_llm(llm or get_llm(), prompt))
    except (TypeError, ValueError, json.JSONDecodeError):
        return result
    for label in result:
        for item in payload.get(label, []) if isinstance(payload, dict) else []:
            filenames = [name for name in item.get("papers", []) if name in organized_evidence["papers"]]
            if len(filenames) < 2:
                continue
            result[label].append({"summary": _safe_summary(item.get("summary")), "papers": filenames, "sources": _sources_for_papers(organized_evidence, filenames)})
    return result
