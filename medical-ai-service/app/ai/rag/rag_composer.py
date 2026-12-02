from __future__ import annotations

import logging
import re as _re
from typing import Any

from app.ai.rag.safety import append_medical_safety_notice, check_semantic_safety

logger = logging.getLogger(__name__)
INLINE_CITATION_PATTERN = _re.compile(r"\[(\d+)\]")
NON_KB_FALLBACK_PREFIX = "以下内容非基于当前知识库，而是基于通用医学信息，仅供参考："
LOW_CONFIDENCE_FALLBACK_NOTICE = "检索到相关文献但置信度不足，本次以通用模式回答。"
NON_KB_MODEL_PREFIXES = (
    NON_KB_FALLBACK_PREFIX,
    "以下内容非基于当前知识库，而是基于通用医学信息：",
)


def ensure_answer_layers(answer: str, *, has_knowledge_base: bool) -> str:
    """Add the stable two-layer contract when the model omits its headings."""
    response_body = (answer or "").strip()
    if not response_body:
        response_body = "暂时没有可显示的回答。"
    if _re.search(r"^##\s+结论\s*$", response_body, flags=_re.MULTILINE) and _re.search(
        r"^##\s+查看证据\s*$", response_body, flags=_re.MULTILINE
    ):
        return response_body
    evidence = (
        "本回答基于已检索到的知识库资料，具体来源见下方引用。"
        if has_knowledge_base
        else "当前知识库未提供可引用证据；以下为通用医学信息，不作为已核实的研究资料。"
    )
    return f"## 结论\n{response_body}\n\n## 查看证据\n{evidence}"


def prepend_safety_notice(answer: str, notice: str) -> str:
    response_body = (answer or "").replace(notice, "").strip()
    conclusion = _re.search(r"^##\s+结论\s*$", response_body, flags=_re.MULTILINE)
    if conclusion is None:
        return "\n\n".join(part for part in (notice, response_body) if part)
    return f"{response_body[:conclusion.end()]}\n{notice}\n{response_body[conclusion.end():].lstrip()}"


async def build_safety_risk_answer(service: Any, question: str, notice: str) -> str:
    try:
        llm_response = await service.llm.achat([
            {"role": "system", "content": service.non_kb_fallback_system_prompt},
            {"role": "user", "content": question},
        ])
    except Exception as exc:
        logger.warning("Safety-risk LLM call failed, using static supplemental answer: %s", exc)
        llm_response = "当前环境暂时无法生成补充说明。请立即寻求线下专业帮助。"
    return prepend_safety_notice(llm_response, notice)


async def build_non_kb_fallback_answer(
    service: Any,
    question: str,
    *,
    fallback_reason: str | None = None,
    safety_checker: Any = check_semantic_safety,
    conversation_history: list[dict[str, str]] | None = None,
) -> str:
    safety_result = await safety_checker(question, llm=service.llm)
    if safety_result.should_refuse:
        return await build_safety_risk_answer(service, question, safety_result.notice)
    try:
        llm_response = await service.llm.achat([
            {"role": "system", "content": service.non_kb_fallback_system_prompt},
            *(conversation_history or []),
            {"role": "user", "content": question},
        ])
    except Exception as exc:
        logger.warning("Non-KB fallback LLM call failed, using static safety answer: %s", exc)
        llm_response = "当前环境暂时无法生成通用医学补充回答。建议根据症状咨询医生或查阅正规医疗资料。"
    response_body = (llm_response or "").strip()
    for prefix in NON_KB_MODEL_PREFIXES:
        if response_body.startswith(prefix):
            response_body = response_body.removeprefix(prefix).lstrip()
            break
    prefixes = [NON_KB_FALLBACK_PREFIX]
    if fallback_reason == "below_display_threshold":
        prefixes.append(LOW_CONFIDENCE_FALLBACK_NOTICE)
    return append_medical_safety_notice("\n".join([*prefixes, response_body]).strip(), question)


def sanitize_inline_citations(answer: str, citation_count: int) -> str:
    def replace(match: _re.Match[str]) -> str:
        index = int(match.group(1))
        return match.group(0) if 1 <= index <= citation_count else ""

    return INLINE_CITATION_PATTERN.sub(replace, answer or "")


def extract_snippet(query: str, content: str, max_chars: int = 150) -> str:
    if not content:
        return ""
    if len(content) <= 80:
        return content
    sentences = [s.strip() for s in _re.split(r"[。！？…\n]+", content) if s.strip()]
    if not sentences:
        return content[:max_chars]
    query_chars = {c for c in query if c.strip() and not c.isascii()}
    if not query_chars:
        query_chars = set(query)

    def _score(sent: str) -> float:
        if not query_chars:
            return 0.0
        return sum(1 for c in query_chars if c in sent) / len(query_chars)

    best_idx = max(range(len(sentences)), key=lambda i: _score(sentences[i]))
    best = sentences[best_idx]
    if len(best) < 20 and len(sentences) > 1:
        parts: list[str] = []
        if best_idx > 0:
            parts.append(sentences[best_idx - 1])
        parts.append(best)
        if best_idx < len(sentences) - 1:
            parts.append(sentences[best_idx + 1])
        best = "".join(parts)
    return best[:max_chars]


def enrich_citations(query: str, citations: list[Any]) -> None:
    for citation in citations:
        if getattr(citation, "snippet", None) is None:
            citation.snippet = extract_snippet(query, citation.content)
        if getattr(citation, "match_score", None) is None:
            raw_score = citation.rerank_score if citation.rerank_score is not None else citation.score
            if raw_score is None:
                citation.match_score = 0.0
            else:
                citation.match_score = max(0.0, min(1.0, float(raw_score)))


def partition_display_citations(
    citations: list[Any],
    min_score: float,
) -> tuple[list[Any], list[Any]]:
    visible: list[Any] = []
    hidden: list[Any] = []
    for citation in citations:
        score = citation.rerank_score if citation.rerank_score is not None else citation.score
        target = visible if score is not None and float(score) >= min_score else hidden
        target.append(citation)
    return visible, hidden


def dedupe_kg_relations(relations: list[dict[str, str]]) -> list[dict[str, str]]:
    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for relation in relations:
        key = (
            relation.get("head") or "",
            relation.get("rel") or "",
            relation.get("tail") or "",
            relation.get("source") or "",
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(relation)
    return deduped


def format_kg_context(relations: list[dict[str, str]]) -> str:
    if not relations:
        return ""
    lines = ["[知识图谱关系]"]
    for relation in relations:
        source = relation.get("source") or "KG"
        lines.append(
            f"- {relation['head']} --{relation['rel']}--> {relation['tail']}（来源: {source}）"
        )
    return "\n".join(lines)
