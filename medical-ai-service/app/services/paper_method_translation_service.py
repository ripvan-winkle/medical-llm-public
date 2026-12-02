from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm.llm_factory import LLMFactory
from app.core.config import settings
from app.db.models.paper import Paper, PaperMethodAnalysis, PaperMethodTranslation
from app.db.session import SessionLocal

NOT_FOUND = "原文未找到"
ACTIVE_STATUSES = ("pending", "running")
_translation_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="paper-method-translation")


def _source_belongs_to_analysis(analysis: PaperMethodAnalysis, source_kind: str, source_key: str, source_text: str) -> bool:
    content = analysis.content or {}
    dimension_key = source_key.partition(":")[0] if source_kind == "evidence" else source_key
    item = content.get(dimension_key)
    if not isinstance(item, dict):
        return False
    if source_kind in {"fact", "interpretation"}:
        return item.get(source_kind) == source_text
    if source_kind == "evidence":
        fragment_id = source_key.partition(":")[2]
        return any(
            isinstance(evidence, dict)
            and str(evidence.get("fragment_id") or "") == fragment_id
            and evidence.get("original_text") == source_text
            for evidence in item.get("evidence", [])
        )
    return False


def request_method_translation(
    db: Session,
    user_id: int,
    paper_id: int,
    analysis_id: int,
    source_kind: str,
    source_key: str,
    source_text: str,
) -> tuple[PaperMethodTranslation | None, bool]:
    if source_text.strip() == NOT_FOUND:
        return None, False
    analysis = db.scalar(
        select(PaperMethodAnalysis).join(PaperMethodAnalysis.paper).where(
            PaperMethodAnalysis.id == analysis_id,
            PaperMethodAnalysis.paper_id == paper_id,
            Paper.user_id == user_id,
        )
    )
    if analysis is None:
        raise ValueError("方法分析不存在")
    if not _source_belongs_to_analysis(analysis, source_kind, source_key, source_text):
        raise ValueError("翻译来源不存在")
    existing = db.scalar(
        select(PaperMethodTranslation).where(
            PaperMethodTranslation.user_id == user_id,
            PaperMethodTranslation.paper_id == paper_id,
            PaperMethodTranslation.method_analysis_id == analysis_id,
            PaperMethodTranslation.source_kind == source_kind,
            PaperMethodTranslation.source_key == source_key,
        )
    )
    if existing is not None:
        return existing, False
    translation = PaperMethodTranslation(
        user_id=user_id,
        paper_id=paper_id,
        method_analysis_id=analysis_id,
        source_kind=source_kind,
        source_key=source_key,
        source_text=source_text.strip(),
        status="pending",
    )
    db.add(translation)
    db.commit()
    db.refresh(translation)
    return translation, True


def list_method_translations(db: Session, user_id: int, paper_id: int, analysis_id: int) -> list[PaperMethodTranslation]:
    return list(
        db.scalars(
            select(PaperMethodTranslation).where(
                PaperMethodTranslation.user_id == user_id,
                PaperMethodTranslation.paper_id == paper_id,
                PaperMethodTranslation.method_analysis_id == analysis_id,
            ).order_by(PaperMethodTranslation.id.asc())
        ).all()
    )


def schedule_method_translation(translation_id: int) -> None:
    _translation_executor.submit(_run_method_translation, translation_id)


def _run_method_translation(translation_id: int) -> None:
    with SessionLocal() as db:
        translation = db.get(PaperMethodTranslation, translation_id)
        if translation is None or translation.status != "pending":
            return
        translation.status = "running"
        db.commit()
        try:
            llm = LLMFactory.create_llm(settings.LLM_PROVIDER, settings.LLM_CONFIG)
            result = llm.chat(
                [{"role": "system", "content": "Translate the supplied English biomedical text into faithful Chinese. Preserve numbers, units, negation, comparisons, and core terms. Return only Chinese translation; add no facts, interpretation, citations, or medical advice."}, {"role": "user", "content": translation.source_text[: settings.CITATION_TRANSLATION_MAX_CHARS]}],
                timeout=settings.CITATION_TRANSLATION_TIMEOUT_SECONDS,
            ).strip()
            if not result:
                raise ValueError("翻译为空")
            translation.translated_text = result
            translation.status = "succeeded"
            translation.error_message = None
        except TimeoutError:
            translation.status = "timed_out"
            translation.error_message = "翻译超时"
        except Exception as exc:
            translation.status = "failed"
            translation.error_message = str(exc)[:2000]
        db.commit()
