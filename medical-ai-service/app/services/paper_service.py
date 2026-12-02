from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.paper import Paper, PaperFragment, PaperMethodAnalysis, PaperNote, PaperParse
from app.db.session import SessionLocal
from app.repositories.paper_repository import get_paper_for_user, list_papers_for_user, paper_statistics_for_user
from app.schemas.paper import PaperPanoramaRead
from app.services.paper_parser_service import parse_paper
from app.services.paper_pre_read_service import build_pre_read_fingerprint, build_pre_read_input, build_pre_read_messages, build_pre_read_section_index, parse_pre_read_response
from app.services.paper_fragment_service import sync_recommended_fragments
from app.services.paper_method_profiles import resolve_method_profile
from app.ai.llm.llm_factory import LLMFactory

_parse_executor = ThreadPoolExecutor(max_workers=settings.PAPER_PARSE_WORKERS, thread_name_prefix="paper-parse")
_pre_read_executor = ThreadPoolExecutor(max_workers=settings.PAPER_PRE_READ_WORKERS, thread_name_prefix="paper-pre-read")

_PANORAMA_OVERVIEW_FIELDS = {
    "background": "background",
    "method": "method",
    "data_validation": "data_validation",
    "results": "results",
    "limitations": "panorama_limitations",
    "highlights": "highlights",
}
_SECTION_REFERENCE = re.compile(r"^S([1-9][0-9]*)$")
_PANORAMA_WORD = re.compile(r"[A-Za-z][A-Za-z'-]+|\d+(?:[.,]\d+)?|[\u3400-\u9fff]")
_PANORAMA_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_PANORAMA_STOP_WORDS = frozenset({"a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "was", "were", "with"})
_NOT_FOUND_PANORAMA_ITEM = {"text": "原文未找到", "evidence": []}
_EMPTY_PRIMARY_READING_CHAIN_ERROR = "AI 预读未生成可核对的主阅读链，请重新预读"
_ORIGINAL_GUIDE_EXCERPT_CHARS = 720


def _panorama_location(section: dict[str, Any]) -> str:
    page_start = section.get("page_start")
    if isinstance(page_start, int) and page_start > 0:
        page_end = section.get("page_end")
        if page_end is None:
            return f"p.{page_start}"
        if isinstance(page_end, int) and page_end >= page_start:
            return f"p.{page_start}" if page_end == page_start else f"p.{page_start}-{page_end}"
    return f"章节：{str(section.get('title') or section.get('key') or '正文').strip() or '正文'}"


def _panorama_evidence(references: object, sections: list[dict[str, Any]]) -> list[dict[str, str]]:
    if not isinstance(references, list):
        return []
    evidence: list[dict[str, str]] = []
    used_indices: set[int] = set()
    for reference in references:
        match = _SECTION_REFERENCE.fullmatch(reference) if isinstance(reference, str) else None
        if match is None:
            continue
        index = int(match.group(1)) - 1
        if index in used_indices or index < 0 or index >= len(sections):
            continue
        section = sections[index]
        original_text = str(section.get("text") or "").strip()
        if not original_text:
            continue
        used_indices.add(index)
        title = str(section.get("title") or section.get("key") or "正文").strip() or "正文"
        evidence.append({"section_title": title, "location_label": _panorama_location(section), "original_text": original_text})
    return evidence


def _panorama_item(value: object, sections: list[dict[str, Any]]) -> dict[str, object]:
    if not isinstance(value, dict):
        return dict(_NOT_FOUND_PANORAMA_ITEM)
    text = value.get("text")
    evidence = _panorama_evidence(value.get("evidence_sections"), sections)
    if not isinstance(text, str) or not text.strip() or not evidence or not _is_panorama_text_supported(text, evidence):
        return dict(_NOT_FOUND_PANORAMA_ITEM)
    return {"text": text.strip(), "evidence": evidence}


def _is_panorama_text_supported(text: str, evidence: list[dict[str, str]]) -> bool:
    """Require a source excerpt or conservative lexical agreement with its resolved anchors."""
    normalized_text = " ".join(text.split()).casefold()
    normalized_sources = [" ".join(item["original_text"].split()).casefold() for item in evidence]
    if not normalized_text or not normalized_sources:
        return False
    if any(normalized_text in source for source in normalized_sources):
        return True

    source_text = " ".join(normalized_sources)
    claim_numbers = set(_PANORAMA_NUMBER.findall(normalized_text))
    if claim_numbers and not claim_numbers <= set(_PANORAMA_NUMBER.findall(source_text)):
        return False

    claim_has_cjk = any("\u3400" <= character <= "\u9fff" for character in normalized_text)
    source_has_cjk = any("\u3400" <= character <= "\u9fff" for character in source_text)
    # The pre-read model can faithfully translate an English source to Chinese (or
    # vice versa), where lexical matching is unavailable. A resolved explicit
    # anchor and the numeric guard are the available deterministic checks.
    if claim_has_cjk != source_has_cjk:
        return True

    claim_tokens = {token for token in _PANORAMA_WORD.findall(normalized_text) if token not in _PANORAMA_STOP_WORDS and not token[0].isdigit()}
    source_tokens = {token for token in _PANORAMA_WORD.findall(source_text) if token not in _PANORAMA_STOP_WORDS and not token[0].isdigit()}
    common_tokens = claim_tokens & source_tokens
    if claim_has_cjk:
        return len(common_tokens) >= 3
    return len(common_tokens) >= 2


def _panorama_tags(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    tags: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        normalized = item.strip()
        if normalized and normalized not in tags:
            tags.append(normalized)
    return tags


def build_paper_panorama(raw: dict, sections: list[dict]) -> dict:
    """Convert parser-validated model output to an evidence-bounded paper panorama."""
    source = build_pre_read_section_index(sections)
    overview = {name: _panorama_item(raw.get(raw_field), source) for name, raw_field in _PANORAMA_OVERVIEW_FIELDS.items()}
    research_chain = raw.get("research_chain")
    return {
        "overview": overview,
        "research_chain": [_panorama_item(item, source) for item in research_chain] if isinstance(research_chain, list) else [],
        "paper_type": raw["paper_type"].strip() if isinstance(raw.get("paper_type"), str) and raw["paper_type"].strip() else None,
        "ai_topics": _panorama_tags(raw.get("ai_topics")),
        "method_tags": _panorama_tags(raw.get("method_tags")),
        "language": raw.get("language") if raw.get("language") in {"zh", "en", "mixed", "other"} else None,
    }


def build_same_paper_original_guide(sections: list[dict[str, Any]]) -> dict[str, object] | None:
    """Offer a conservative reading entry when the model misses an otherwise usable source."""
    source = [section for section in sections if isinstance(section.get("text"), str) and section["text"].strip()]
    if not source:
        return None
    selected = source[:2]
    items = []
    for section in selected:
        original_text = " ".join(str(section["text"]).split())[:_ORIGINAL_GUIDE_EXCERPT_CHARS]
        title = str(section.get("title") or section.get("key") or "正文").strip() or "正文"
        evidence = {"section_title": title, "location_label": _panorama_location(section), "original_text": original_text}
        items.append({"text": original_text, "evidence": [evidence]})
    return {
        "overview": {"background": items[0]},
        "research_chain": items,
        "paper_type": None,
        "ai_topics": [],
        "method_tags": [],
        "language": None,
        "source_kind": "original_guide",
    }


def resolved_method_profile_payload(paper: Paper) -> dict[str, str]:
    raw_type = paper.method_profile_override
    if raw_type is None and paper.pre_read is not None:
        raw_type = (paper.pre_read.panorama or {}).get("paper_type")
    profile = resolve_method_profile(raw_type if isinstance(raw_type, str) else None)
    return {
        "id": profile.id,
        "label": profile.label,
        "template_version": profile.template_version,
        "classification_source": "user_override" if paper.method_profile_override else "ai_or_unknown",
    }


def paper_list_payload(paper: Paper) -> dict[str, object]:
    from app.schemas.paper import PaperListItem

    return {**PaperListItem.model_validate(paper).model_dump(exclude={"resolved_method_profile"}), "resolved_method_profile": resolved_method_profile_payload(paper)}


def paper_read_payload(paper: Paper) -> dict[str, object]:
    from app.schemas.paper import PaperRead

    return {
        **PaperRead.model_validate(paper).model_dump(exclude={"resolved_method_profile"}),
        **paper_detail_payload(paper),
    }


def paper_detail_payload(paper: Paper) -> dict[str, object]:
    page_count = paper.parse.page_count if paper.parse is not None else None
    pre_read = paper.pre_read
    panorama = None
    if pre_read is not None and isinstance(pre_read.panorama, dict):
        raw = pre_read.panorama
        panorama = PaperPanoramaRead(
            overview=raw.get("overview", {}),
            research_chain=raw.get("research_chain", []),
            paper_type=raw.get("paper_type"),
            ai_topics=raw.get("ai_topics", []),
            method_tags=raw.get("method_tags", []),
            language=raw.get("language"),
            page_count=page_count,
            analysis_version=pre_read.analysis_version,
            source_kind=raw.get("source_kind", "ai_draft"),
        ).model_dump()
    return {
        "parse_error": paper.parse.error_message if paper.parse else None,
        "pre_read_error": pre_read.error_message if pre_read else None,
        "pre_read_content": pre_read.content if pre_read else None,
        "page_count": page_count,
        "panorama": panorama,
        "resolved_method_profile": resolved_method_profile_payload(paper),
    }


def has_primary_reading_chain(panorama: dict[str, object]) -> bool:
    overview = panorama.get("overview")
    chain = panorama.get("research_chain")
    has_overview_evidence = isinstance(overview, dict) and any(
        isinstance(item, dict) and isinstance(item.get("evidence"), list) and bool(item["evidence"])
        for item in overview.values()
    )
    has_chain_evidence = isinstance(chain, list) and any(
        isinstance(item, dict) and isinstance(item.get("evidence"), list) and bool(item["evidence"])
        for item in chain
    )
    return has_overview_evidence and has_chain_evidence


def list_owned_papers(db: Session, user_id: int, *, status_filter: str | None, page: int, page_size: int) -> tuple[list[Paper], int]:
    papers, total = list_papers_for_user(db, user_id, status_filter=status_filter, limit=page_size, offset=(page - 1) * page_size)
    if any(reconcile_pre_read_user_status(db, paper) for paper in papers):
        db.commit()
    return papers, total


def get_owned_paper(db: Session, user_id: int, paper_id: int) -> Paper | None:
    paper = get_paper_for_user(db, user_id, paper_id)
    if paper is not None and reconcile_pre_read_user_status(db, paper):
        db.commit()
    return paper


def reconcile_pre_read_user_status(db: Session, paper: Paper) -> bool:
    if paper.pre_read_status not in {"pre_read_done", "pre_read_failed"}:
        return False
    if paper.pre_read is None:
        if paper.pre_read_status == "pre_read_done" and paper.user_status == "pending":
            paper.user_status = "pre_read"
            return True
        return False
    panorama = paper.pre_read.panorama if paper.pre_read is not None else None
    if not isinstance(panorama, dict) or not has_primary_reading_chain(panorama):
        fallback = build_same_paper_original_guide(paper.parse.sections or []) if paper.parse is not None else None
        if fallback is not None:
            paper.pre_read.panorama = fallback
            paper.pre_read.error_message = None
            paper.pre_read_status = "pre_read_done"
            if paper.user_status == "pending":
                paper.user_status = "pre_read"
            return True
        paper.pre_read_status = "pre_read_failed"
        if paper.pre_read is not None:
            paper.pre_read.error_message = _EMPTY_PRIMARY_READING_CHAIN_ERROR
        if paper.user_status == "pre_read":
            paper.user_status = "pending"
        return True
    if paper.pre_read_status == "pre_read_failed":
        return False
    if paper.user_status != "pending":
        return False
    paper.user_status = "pre_read"
    return True


def create_uploaded_paper(db: Session, user_id: int, filename: str, content: bytes, focus_direction: str | None = None) -> Paper:
    if len(content) > settings.PAPER_MAX_UPLOAD_BYTES:
        raise ValueError("PDF 文件不能超过 100MB")
    count, total_size = db.execute(
        select(func.count(Paper.id), func.coalesce(func.sum(Paper.file_size), 0)).where(Paper.user_id == user_id)
    ).one()
    if count >= settings.PAPER_MAX_FILES_PER_USER or total_size + len(content) > settings.PAPER_MAX_STORAGE_BYTES:
        raise ValueError("个人论文存储配额已满")
    safe_name = Path(filename).name.strip() or "paper.pdf"
    storage_root = Path(settings.PAPER_STORAGE_ROOT) / str(user_id)
    storage_root.mkdir(parents=True, exist_ok=True)
    destination = storage_root / f"{uuid4().hex}.pdf"
    temporary = destination.with_suffix(".uploading")
    try:
        temporary.write_bytes(content)
        temporary.replace(destination)
        paper = Paper(
            user_id=user_id,
            original_filename=safe_name,
            storage_path=str(destination.relative_to(Path(settings.PAPER_STORAGE_ROOT))),
            content_sha256=sha256(content).hexdigest(),
            file_size=len(content),
            focus_direction=focus_direction.strip() if focus_direction else None,
        )
        db.add(paper)
        db.commit()
        db.refresh(paper)
        return paper
    except Exception:
        temporary.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise


def schedule_parse(paper_id: int) -> None:
    _parse_executor.submit(_parse_paper_task, paper_id)


def schedule_pre_read(paper_id: int, *, force: bool = False) -> None:
    _pre_read_executor.submit(_pre_read_paper_task, paper_id, force)


def retry_owned_paper_parse(db: Session, user_id: int, paper_id: int) -> Paper | None:
    paper = get_owned_paper(db, user_id, paper_id)
    if paper is None:
        return None
    if paper.parse_status == "parsing":
        raise ValueError("论文正在解析")
    paper.parse_status = "parsing"
    db.commit()
    db.refresh(paper)
    schedule_parse(paper.id)
    return paper


def get_paper_statistics(db: Session, user_id: int) -> dict[str, int]:
    return paper_statistics_for_user(db, user_id)


def request_owned_paper_pre_read(db: Session, user_id: int, paper_id: int, *, force: bool) -> Paper | None:
    paper = get_owned_paper(db, user_id, paper_id)
    if paper is None:
        return None
    if paper.parse_status != "parsed":
        raise ValueError("论文尚未解析完成")
    if paper.pre_read_status == "pre_reading":
        raise ValueError("论文正在预读")
    paper.pre_read_status = "pre_reading"
    db.commit()
    db.refresh(paper)
    schedule_pre_read(paper.id, force=force)
    return paper


def update_owned_paper_focus_direction(db: Session, user_id: int, paper_id: int, focus_direction: str | None) -> Paper | None:
    paper = get_owned_paper(db, user_id, paper_id)
    if paper is None:
        return None
    paper.focus_direction = focus_direction.strip() if focus_direction else None
    db.commit()
    db.refresh(paper)
    return paper


def update_owned_paper_method_profile_override(db: Session, user_id: int, paper_id: int, profile_id: str, reason: str) -> Paper | None:
    paper = get_owned_paper(db, user_id, paper_id)
    if paper is None:
        return None
    paper.method_profile_override = profile_id
    paper.method_profile_override_reason = reason
    db.commit()
    db.refresh(paper)
    return paper


def update_owned_paper_user_status(db: Session, user_id: int, paper_id: int, user_status: str) -> Paper | None:
    paper = get_owned_paper(db, user_id, paper_id)
    if paper is None:
        return None
    paper.user_status = user_status
    db.commit()
    db.refresh(paper)
    return paper


def list_owned_paper_notes(db: Session, user_id: int, paper_id: int) -> list[PaperNote] | None:
    if get_owned_paper(db, user_id, paper_id) is None:
        return None
    return list(db.scalars(select(PaperNote).where(PaperNote.paper_id == paper_id, PaperNote.user_id == user_id).order_by(PaperNote.updated_at.desc(), PaperNote.id.desc())).all())


def create_owned_paper_note(db: Session, user_id: int, paper_id: int, *, content: str, fragment_id: int | None, method_analysis_id: int | None = None) -> PaperNote | None:
    if get_owned_paper(db, user_id, paper_id) is None:
        return None
    if fragment_id is not None and db.scalar(select(PaperFragment).where(PaperFragment.id == fragment_id, PaperFragment.paper_id == paper_id)) is None:
        raise ValueError("片段不属于当前论文")
    if method_analysis_id is not None and db.scalar(select(PaperMethodAnalysis).where(PaperMethodAnalysis.id == method_analysis_id, PaperMethodAnalysis.paper_id == paper_id)) is None:
        raise ValueError("方法分析不属于当前论文")
    note = PaperNote(user_id=user_id, paper_id=paper_id, fragment_id=fragment_id, method_analysis_id=method_analysis_id, content=content.strip())
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


def update_owned_paper_note(db: Session, user_id: int, paper_id: int, note_id: int, *, content: str) -> PaperNote | None:
    note = db.scalar(select(PaperNote).where(PaperNote.id == note_id, PaperNote.paper_id == paper_id, PaperNote.user_id == user_id))
    if note is None:
        return None
    note.content = content.strip()
    db.commit()
    db.refresh(note)
    return note


def delete_owned_paper_note(db: Session, user_id: int, paper_id: int, note_id: int) -> bool:
    note = db.scalar(select(PaperNote).where(PaperNote.id == note_id, PaperNote.paper_id == paper_id, PaperNote.user_id == user_id))
    if note is None:
        return False
    db.delete(note)
    db.commit()
    return True


def delete_owned_paper(db: Session, user_id: int, paper_id: int) -> bool:
    paper = get_owned_paper(db, user_id, paper_id)
    if paper is None:
        return False
    path = Path(settings.PAPER_STORAGE_ROOT) / paper.storage_path
    db.delete(paper)
    db.commit()
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise RuntimeError("论文数据库记录已删除，但原始文件清理失败") from exc
    return True


def _parse_paper_task(paper_id: int) -> None:
    with SessionLocal() as db:
        paper = db.get(Paper, paper_id)
        if paper is None or paper.parse_status != "parsing":
            return
        try:
            parsed = parse_paper(Path(settings.PAPER_STORAGE_ROOT) / paper.storage_path)
            paper.parse = PaperParse(
                parser_name=parsed.parser_name,
                parsed_text=parsed.text,
                sections=parsed.sections,
                tables=parsed.tables,
                page_count=parsed.page_count,
            )
            paper.parse_status = "parsed"
            paper.pre_read_status = "pre_reading"
            db.commit()
            schedule_pre_read(paper.id)
            return
        except Exception as exc:
            db.rollback()
            failed_paper = db.get(Paper, paper_id)
            if failed_paper is None:
                return
            failed_paper.parse = PaperParse(parser_name="unavailable", error_message=str(exc))
            failed_paper.parse_status = "parse_failed"
            failed_paper.pre_read_status = "pending"
            db.commit()


def _pre_read_paper_task(paper_id: int, force: bool) -> None:
    with SessionLocal() as db:
        paper = db.get(Paper, paper_id)
        if paper is None or paper.parse_status != "parsed" or paper.pre_read_status != "pre_reading" or paper.parse is None:
            return
        fingerprint = build_pre_read_fingerprint(paper.parse.sections, paper.focus_direction, settings.PAPER_PRE_READ_PROMPT_VERSION)
        if not force and paper.pre_read is not None and paper.pre_read.input_fingerprint == fingerprint and paper.pre_read.content:
            paper.pre_read_status = "pre_read_done"
            if paper.user_status == "pending":
                paper.user_status = "pre_read"
            db.commit()
            return
        try:
            source = build_pre_read_input(paper.parse.sections, settings.PAPER_PRE_READ_SECTION_CHARS)
            llm = LLMFactory.create_llm(settings.LLM_PROVIDER, settings.LLM_CONFIG)
            content = parse_pre_read_response(llm.chat(build_pre_read_messages(source, paper.focus_direction), timeout=settings.PAPER_PRE_READ_TIMEOUT_SECONDS))
            from app.db.models.paper import PaperPreRead
            panorama = build_paper_panorama(content, paper.parse.sections or [])
            if not has_primary_reading_chain(panorama):
                fallback = build_same_paper_original_guide(paper.parse.sections or [])
                if fallback is None:
                    raise ValueError(_EMPTY_PRIMARY_READING_CHAIN_ERROR)
                panorama = fallback
            if paper.pre_read is None:
                paper.pre_read = PaperPreRead(input_fingerprint=fingerprint, prompt_version=settings.PAPER_PRE_READ_PROMPT_VERSION, content=content, panorama=panorama)
            else:
                if force and paper.pre_read.content is not None:
                    paper.pre_read.analysis_version += 1
                paper.pre_read.input_fingerprint = fingerprint
                paper.pre_read.prompt_version = settings.PAPER_PRE_READ_PROMPT_VERSION
                paper.pre_read.content = content
                paper.pre_read.panorama = panorama
                paper.pre_read.error_message = None
            sync_recommended_fragments(db, paper)
            if content.get("paper_title"):
                paper.title = content["paper_title"]
            paper.pre_read_status = "pre_read_done"
            if paper.user_status == "pending":
                paper.user_status = "pre_read"
            db.commit()
        except Exception as exc:
            db.rollback()
            failed_paper = db.get(Paper, paper_id)
            if failed_paper is None:
                return
            from app.db.models.paper import PaperPreRead
            if failed_paper.pre_read is None:
                failed_paper.pre_read = PaperPreRead(input_fingerprint=fingerprint, prompt_version=settings.PAPER_PRE_READ_PROMPT_VERSION, error_message=str(exc))
            else:
                failed_paper.pre_read.error_message = str(exc)
            failed_paper.pre_read_status = "pre_read_failed"
            db.commit()
