from __future__ import annotations

from hashlib import sha256
import json
from typing import Any
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.common.time import utc_now_naive
from app.db.models.paper import Paper, PaperFragment, PaperMethodAnalysis
from app.db.session import SessionLocal
from app.ai.llm.llm_factory import LLMFactory
from app.services.paper_method_profiles import project_method_content, resolve_method_profile

METHOD_DIMENSIONS = ("data_and_source", "sample", "study_design", "task_and_method", "comparators", "training_and_validation", "metrics_and_boundaries", "risks_and_reuse")
_method_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="paper-method")


def _location(section: dict[str, Any]) -> str:
    page = section.get("page_start")
    if isinstance(page, int) and page > 0:
        end = section.get("page_end")
        return f"p.{page}" if not isinstance(end, int) or end == page else f"p.{page}-{end}"
    return f"章节：{section.get('title') or '正文'}"


def _resolve_evidence_section(reference: str, sections: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Resolve only an explicit, unambiguous parser section reference."""
    normalized = reference.strip().casefold()
    if normalized.startswith("s") and normalized[1:].isdigit():
        index = int(normalized[1:]) - 1
        if 0 <= index < len(sections) and str(sections[index].get("text") or "").strip():
            return sections[index]
        return None
    matches = [
        section
        for section in sections
        if str(section.get("title") or section.get("key") or "").strip().casefold() == normalized
        and str(section.get("text") or "").strip()
    ]
    return matches[0] if len(matches) == 1 else None


def build_method_analysis_payload(draft: dict[str, Any], sections: list[dict[str, Any]] | None, *, dimensions: tuple[str, ...] = METHOD_DIMENSIONS) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    source = sections or []
    for dimension in dimensions:
        candidate = draft.get(dimension)
        item: dict[str, Any] = candidate if isinstance(candidate, dict) else {}
        wanted_candidate = item.get("evidence_sections")
        wanted: list[Any] = wanted_candidate if isinstance(wanted_candidate, list) else []
        evidence: list[dict[str, Any]] = []
        for title in wanted:
            matched = _resolve_evidence_section(title, source) if isinstance(title, str) else None
            if matched:
                evidence.append({"section_title": str(matched.get("title") or title), "location_label": _location(matched), "original_text": str(matched["text"]).strip()})
        reason = item.get("reason") if isinstance(item.get("reason"), str) and item["reason"].strip() else None
        if item.get("state") == "not_applicable" and reason:
            output[dimension] = {"state": "not_applicable", "reason": reason, "fact": None, "interpretation": None, "evidence": []}
            continue
        fact = item.get("fact") if isinstance(item.get("fact"), str) and item["fact"].strip() and evidence else "原文未找到"
        output[dimension] = {"fact": fact, "interpretation": item.get("interpretation") if evidence and isinstance(item.get("interpretation"), str) else None, "evidence": evidence}
    return output


def materialize_method_evidence(db: Session, paper: Paper, payload: dict[str, dict[str, Any]]) -> None:
    for item in payload.values():
        for evidence in item["evidence"]:
            source_key = sha256(f"{evidence['section_title']}\n{evidence['original_text']}".encode()).hexdigest()
            fragment = db.scalar(select(PaperFragment).where(PaperFragment.paper_id == paper.id, PaperFragment.source_key == source_key))
            if fragment is None:
                label = evidence["location_label"]
                pages = label.removeprefix("p.").split("-") if label.startswith("p.") else []
                page_start = int(pages[0]) if pages and pages[0].isdigit() else None
                page_end = int(pages[-1]) if len(pages) > 1 and pages[-1].isdigit() else page_start
                fragment = PaperFragment(paper_id=paper.id, source_key=source_key, section_title=evidence["section_title"], page_start=page_start, page_end=page_end, original_text=evidence["original_text"])
                db.add(fragment)
                db.flush()
            evidence["fragment_id"] = fragment.id


def start_method_analysis(db: Session, paper: Paper, *, retry: bool = False) -> tuple[PaperMethodAnalysis, bool]:
    sections = paper.parse.sections if paper.parse else []
    fingerprint = sha256(repr(sections).encode()).hexdigest()
    active = db.scalar(select(PaperMethodAnalysis).where(PaperMethodAnalysis.paper_id == paper.id, PaperMethodAnalysis.status.in_(("pending", "running"))).order_by(PaperMethodAnalysis.id.desc()))
    if active is not None:
        return active, False
    raw_type = paper.method_profile_override
    if raw_type is None and paper.pre_read is not None:
        raw_type = (paper.pre_read.panorama or {}).get("paper_type")
    profile = resolve_method_profile(raw_type if isinstance(raw_type, str) else None)
    analysis = PaperMethodAnalysis(paper_id=paper.id, input_fingerprint=fingerprint, status="pending", prompt_version=settings.PAPER_METHOD_PROMPT_VERSION, profile_id=profile.id, template_version=profile.template_version, classification_source="user_override" if paper.method_profile_override else "ai_or_unknown", model_name=settings.QWEN_MODEL if settings.LLM_PROVIDER == "qwen" else settings.DEEPSEEK_MODEL)
    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    return analysis, True


def method_analysis_payload(analysis: PaperMethodAnalysis) -> dict[str, Any]:
    profile = resolve_method_profile(analysis.profile_id)
    return {"id": analysis.id, "paper_id": analysis.paper_id, "status": analysis.status, "prompt_version": analysis.prompt_version, "model_name": analysis.model_name, "profile": {"id": profile.id, "label": profile.label, "template_version": analysis.template_version or profile.template_version, "classification_source": analysis.classification_source or "legacy"}, "content": project_method_content(analysis.content, profile), "error_message": analysis.error_message, "created_at": analysis.created_at, "updated_at": analysis.updated_at}


def schedule_method_analysis(analysis_id: int) -> None:
    _method_executor.submit(_run_method_analysis, analysis_id)


def _run_method_analysis(analysis_id: int) -> None:
    with SessionLocal() as db:
        analysis = db.get(PaperMethodAnalysis, analysis_id)
        if analysis is None or analysis.status != "pending" or analysis.paper is None or analysis.paper.parse is None:
            return
        analysis.status = "running"
        analysis.started_at = utc_now_naive()
        db.commit()
        try:
            sections = analysis.paper.parse.sections or []
            source = "\n\n".join(f"[S{index}: {item.get('title') or item.get('key') or '正文'}]\n{str(item.get('text') or '')[:3000]}" for index, item in enumerate(sections[:20], start=1))
            profile = resolve_method_profile(analysis.profile_id)
            dimension_keys = tuple(dimension.key for dimension in profile.dimensions)
            keys = ", ".join(dimension_keys)
            messages = [
                {"role": "system", "content": f"你是论文方法精读助手。只返回 JSON 对象，键只能是：{keys}。每项包含 fact、interpretation、evidence_sections；仅当该维度对当前论文明确不适用时可返回 state='not_applicable' 和简短 reason，且不得给出事实或证据。fact 只能转述给定原文；evidence_sections 必须是支持该项的方括号章节标识（例如 S3），不得写章节名称、页码或不存在的标识。找不到写空字符串和空数组，不得编造页码或医疗建议。"},
                {"role": "user", "content": source},
            ]
            raw = LLMFactory.create_llm(settings.LLM_PROVIDER, settings.LLM_CONFIG).chat(messages, timeout=settings.PAPER_PRE_READ_TIMEOUT_SECONDS).strip()
            if raw.startswith("```"):
                raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            content = project_method_content(build_method_analysis_payload(json.loads(raw), sections, dimensions=dimension_keys), profile)
            materialize_method_evidence(db, analysis.paper, content)
            analysis.content = content
            analysis.status = "succeeded"
            analysis.error_message = None
        except Exception as exc:
            analysis.status = "failed"
            analysis.error_message = str(exc)[:2000]
        analysis.completed_at = utc_now_naive()
        db.commit()
