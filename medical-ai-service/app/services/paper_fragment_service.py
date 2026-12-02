from __future__ import annotations

from hashlib import sha256
import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.ai.llm.llm_factory import LLMFactory
from app.core.config import settings
from app.db.models.paper import Paper, PaperFragment, PaperFragmentDraft


class FragmentTermDraft(BaseModel):
    english: str = Field(min_length=1, max_length=100)
    translation: str = Field(min_length=1, max_length=100)


class FragmentDraftResponse(BaseModel):
    translation: str = Field(min_length=1, max_length=4000)
    explanation: str = Field(min_length=1, max_length=4000)
    terms: list[FragmentTermDraft] = Field(default_factory=list, max_length=12)


def resolve_recommended_fragment(sections: list[dict[str, Any]] | None, *, section_title: str) -> dict[str, str]:
    normalized_title = section_title.split(" (p.", 1)[0].strip().casefold()
    section = next(
        (
            candidate
            for candidate in sections or []
            if str(candidate.get("title") or "").strip().casefold() == normalized_title
            or str(candidate.get("key") or "").strip().casefold() == normalized_title
        ),
        None,
    )
    if section is None:
        raise ValueError("推荐片段未在已解析原文中找到")
    title = str(section.get("title") or section_title).strip() or "正文"
    original_text = str(section.get("text") or "").strip()
    if not original_text:
        raise ValueError("推荐片段没有可展示的原文")
    page_start, page_end = section.get("page_start"), section.get("page_end")
    if isinstance(page_start, int) and page_start > 0:
        location_label = f"p.{page_start}" if not isinstance(page_end, int) or page_end == page_start else f"p.{page_start}-{page_end}"
        precision = "page"
    else:
        location_label = f"章节：{title}"
        precision = "section"
    return {
        "section_title": title,
        "location_label": location_label,
        "location_precision": precision,
        "original_text": original_text,
    }


def sync_recommended_fragments(db: Session, paper: Paper) -> list[PaperFragment]:
    sections = paper.parse.sections if paper.parse else None
    recommended = (paper.pre_read.content or {}).get("recommended_sections") if paper.pre_read and paper.pre_read.content else []
    fragments: list[PaperFragment] = []
    for item in recommended if isinstance(recommended, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("section_title"), str):
            continue
        try:
            resolved = resolve_recommended_fragment(sections, section_title=item["section_title"])
        except ValueError:
            # Historical AI recommendations can name an unavailable parse section.
            # Do not invent evidence or prevent the remaining verified fragments.
            continue
        source_key = sha256(f"{resolved['section_title']}\n{resolved['original_text']}".encode()).hexdigest()
        fragment = next((existing for existing in paper.fragments if existing.source_key == source_key), None)
        if fragment is None:
            page_start = None
            page_end = None
            if resolved["location_precision"] == "page":
                section = next(section for section in sections or [] if str(section.get("text") or "").strip() == resolved["original_text"])
                page_start = section.get("page_start") if isinstance(section.get("page_start"), int) else None
                page_end = section.get("page_end") if isinstance(section.get("page_end"), int) else None
            fragment = PaperFragment(paper=paper, source_key=source_key, section_title=resolved["section_title"], page_start=page_start, page_end=page_end, original_text=resolved["original_text"])
            db.add(fragment)
        fragments.append(fragment)
    db.flush()
    return fragments


def ensure_recommended_fragments(db: Session, paper: Paper) -> list[PaperFragment]:
    """Backfill persisted evidence for papers that were pre-read before V4.5."""
    fragments = sync_recommended_fragments(db, paper)
    if fragments:
        db.commit()
    return fragments


def parse_fragment_draft_response(response: str) -> dict[str, Any]:
    value = response.strip()
    if value.startswith("```"):
        value = value.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    try:
        return FragmentDraftResponse.model_validate(json.loads(value)).model_dump(mode="json")
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError("AI 片段释义结果格式无效") from exc


def fragment_read_payload(fragment: PaperFragment) -> dict[str, Any]:
    if fragment.page_start is None:
        location_label, location_precision = f"章节：{fragment.section_title}", "section"
    elif fragment.page_end is None or fragment.page_end == fragment.page_start:
        location_label, location_precision = f"p.{fragment.page_start}", "page"
    else:
        location_label, location_precision = f"p.{fragment.page_start}-{fragment.page_end}", "page"
    return {
        "id": fragment.id,
        "paper_id": fragment.paper_id,
        "section_title": fragment.section_title,
        "location_label": location_label,
        "location_precision": location_precision,
        "original_text": fragment.original_text,
        "ai_draft": (
            {"translation": fragment.draft.translation, "explanation": fragment.draft.explanation, "terms": fragment.draft.terms or []}
            if fragment.draft and fragment.draft.translation and fragment.draft.explanation
            else None
        ),
    }


def generate_fragment_draft(db: Session, fragment: PaperFragment) -> dict[str, Any]:
    messages = [
        {"role": "system", "content": "你是医学 AI 论文精读助手。只输出一个无 Markdown、无解释前后缀的 JSON 对象：{\"translation\":\"不超过500字的中文翻译\",\"explanation\":\"不超过500字的中文解释\",\"terms\":[{\"english\":\"英文原词\",\"translation\":\"中文释义\"}]}。terms 最多 8 个，必须保留英文原词；不得编造页码、不得给医疗建议。"},
        {"role": "user", "content": f"章节：{fragment.section_title}\n\n英文原文：\n{fragment.original_text[:6000]}"},
    ]
    llm = LLMFactory.create_llm(settings.LLM_PROVIDER, settings.LLM_CONFIG)
    content = parse_fragment_draft_response(llm.chat(messages, timeout=settings.PAPER_PRE_READ_TIMEOUT_SECONDS))
    if fragment.draft is None:
        fragment.draft = PaperFragmentDraft(**content)
    else:
        fragment.draft.translation = content["translation"]
        fragment.draft.explanation = content["explanation"]
        fragment.draft.terms = content["terms"]
        fragment.draft.error_message = None
    db.commit()
    db.refresh(fragment)
    return {**fragment_read_payload(fragment), **content}
