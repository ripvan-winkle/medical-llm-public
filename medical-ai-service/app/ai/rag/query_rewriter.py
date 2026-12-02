"""Query rewriting helpers for medical RAG retrieval."""

from __future__ import annotations

import logging
import re
from typing import Any

from app.ai.llm import get_llm
from app.ai.rag.medical_terms import COLLOQUIAL_TO_MEDICAL, MEDICAL_KEYWORDS
from app.core.config import settings

logger = logging.getLogger(__name__)


FULL_REWRITE_PROMPT = """你是一个医疗查询改写专家。用户会用口语化表达描述症状或询问医学问题。
请将用户的查询改写为1-3条更精确的医学表述，用于在医学知识库中检索。
要求：
1. 将口语化症状描述转换为医学术语
2. 保留原始查询的核心意图
3. 每条改写独立完整，可以单独用于检索
4. 输出格式：每行一条改写，不要编号，不要任何其他内容

可参考的医学术语包括：{keywords}

用户查询：{query}
"""

CROSS_LINGUAL_REWRITE_PROMPT = """Translate this medical retrieval query into concise English.
Keep the medical meaning and important entities unchanged. Return one query only, without explanation or numbering.

Query: {query}
"""

def _append_unique(items: list[str], values: tuple[str, ...] | list[str]) -> None:
    seen = set(items)
    for value in values:
        if value and value not in seen:
            items.append(value)
            seen.add(value)


def light_rewrite(query: str) -> str:
    stripped = (query or "").strip()
    if not stripped:
        return ""

    terms: list[str] = []
    lowered = stripped.lower()
    for phrase, mapped_terms in COLLOQUIAL_TO_MEDICAL.items():
        if phrase.lower() in lowered:
            _append_unique(terms, list(mapped_terms))

    for keyword in sorted(MEDICAL_KEYWORDS, key=len, reverse=True):
        if keyword.lower() in lowered:
            _append_unique(terms, [keyword])

    if not terms:
        return stripped

    enhanced = f"{stripped} {' '.join(terms)}"
    logger.info("RAG query rewrite light: %s -> %s", stripped, enhanced)
    return enhanced


def _parse_full_rewrite_response(text: str, original_query: str) -> list[str]:
    variants: list[str] = []
    for line in (text or "").splitlines():
        cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)、])\s*", "", line).strip()
        if cleaned and cleaned not in variants:
            variants.append(cleaned)
        if len(variants) >= 3:
            break
    return variants or [original_query]


def full_rewrite(query: str, llm: Any | None = None) -> list[str]:
    stripped = (query or "").strip()
    if not stripped:
        return [""]
    llm = llm or get_llm()
    try:
        if hasattr(llm, "chat"):
            keyword_hint = "、".join(MEDICAL_KEYWORDS[:80])
            response = llm.chat([{"role": "user", "content": FULL_REWRITE_PROMPT.format(query=stripped, keywords=keyword_hint)}])
        else:
            raise RuntimeError("LLM does not expose sync chat()")
        variants = _parse_full_rewrite_response(response, stripped)[:3]
        logger.info("RAG query rewrite full: %s -> %s", stripped, variants)
        return variants
    except Exception as exc:
        logger.warning("RAG query rewrite full failed, fallback to original query: %s", exc)
        return [stripped]


def cross_lingual_rewrite(query: str, llm: Any | None = None) -> list[str]:
    stripped = (query or "").strip()
    if not stripped:
        return [""]
    llm = llm or get_llm()
    try:
        if not hasattr(llm, "chat"):
            raise RuntimeError("LLM does not expose sync chat()")
        response = llm.chat(
            [{"role": "user", "content": CROSS_LINGUAL_REWRITE_PROMPT.format(query=stripped)}]
        )
        translated = _parse_full_rewrite_response(response, stripped)
        variants: list[str] = []
        _append_unique(variants, [stripped, *translated])
        logger.info("RAG query rewrite cross_lingual: %s -> %s", stripped, variants)
        return variants
    except Exception as exc:
        logger.warning("RAG query rewrite cross_lingual failed, fallback to original query: %s", exc)
        return [stripped]


def rewrite_query(
    query: str,
    mode: str | None = None,
    llm: Any | None = None,
    *,
    enabled: bool | None = None,
) -> list[str]:
    if enabled is False:
        return [(query or "").strip()]
    final_mode = (mode or settings.RAG_QUERY_REWRITE_MODE or "light").lower()
    if final_mode == "full":
        variants = full_rewrite(query, llm=llm)
    elif final_mode == "cross_lingual":
        variants = cross_lingual_rewrite(query, llm=llm)
    elif final_mode == "light":
        variants = [light_rewrite(query)]
    else:
        logger.warning("Unknown RAG query rewrite mode %s, fallback to original query", final_mode)
        variants = [(query or "").strip()]
    return variants


__all__ = [
    "light_rewrite",
    "full_rewrite",
    "cross_lingual_rewrite",
    "rewrite_query",
    "COLLOQUIAL_TO_MEDICAL",
    "MEDICAL_KEYWORDS",
]
