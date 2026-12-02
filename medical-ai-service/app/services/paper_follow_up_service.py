from hashlib import sha256
import json
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm.llm_factory import LLMFactory
from app.core.config import settings
from app.db.models.paper import PaperFollowUp, PaperFragment, PaperMethodAnalysis
from app.services.paper_service import get_owned_paper

FollowUpStatus = Literal["supported", "not_found", "out_of_scope"]
FOLLOW_UP_CONTRACT_VERSION = "v5"
_NOT_FOUND_ANSWER = "原文未找到：请进一步限定到当前论文中已打开的证据片段。"
_OUT_OF_SCOPE_ANSWER = "此追问仅能基于当前论文的当前证据回答，不能比较其他论文、使用外部知识或提供通用建议。"
_UNAVAILABLE_ANSWER = "暂时无法核对当前证据，请稍后重新提问。"


def _fragment_location(fragment: PaperFragment) -> str:
    if fragment.page_start is None:
        return f"章节：{fragment.section_title}"
    if fragment.page_end is None or fragment.page_end == fragment.page_start:
        return f"p.{fragment.page_start}"
    return f"p.{fragment.page_start}-{fragment.page_end}"


def _analysis_evidence(analysis: PaperMethodAnalysis | None) -> dict[str, Any] | None:
    if analysis is None or not isinstance(analysis.content, dict):
        return None
    for dimension in analysis.content.values():
        if not isinstance(dimension, dict):
            continue
        evidence = dimension.get("evidence")
        if not isinstance(evidence, list):
            continue
        for item in evidence:
            if isinstance(item, dict) and isinstance(item.get("original_text"), str) and item["original_text"].strip():
                return {
                    "fragment_id": item.get("fragment_id"),
                    "method_analysis_id": analysis.id,
                    "section_title": item.get("section_title") or "方法分析证据",
                    "location_label": item.get("location_label") or "当前方法分析",
                    "original_text": item["original_text"].strip(),
                }
    return None


def _resolve_follow_up_evidence(fragment: PaperFragment | None, analysis: PaperMethodAnalysis | None) -> dict[str, Any] | None:
    if fragment is not None:
        return {
            "fragment_id": fragment.id,
            "method_analysis_id": analysis.id if analysis is not None else None,
            "section_title": fragment.section_title,
            "location_label": _fragment_location(fragment),
            "original_text": fragment.original_text.strip(),
        }
    return _analysis_evidence(analysis)


def _normalise_atomic_decision(raw: str, evidence: dict[str, Any]) -> tuple[FollowUpStatus, str, str]:
    try:
        parsed = json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip())
    except (TypeError, json.JSONDecodeError):
        return "not_found", _NOT_FOUND_ANSWER, "current_evidence_not_found"
    status = parsed.get("status") if isinstance(parsed, dict) else None
    reason_code = parsed.get("reason_code") if isinstance(parsed, dict) else None
    answer = parsed.get("answer") if isinstance(parsed, dict) else None
    expected_reason = {"supported": "supported_current_evidence", "not_found": "current_evidence_not_found", "out_of_scope": "outside_current_evidence_scope"}
    if status not in expected_reason or reason_code != expected_reason[status]:
        return "not_found", _NOT_FOUND_ANSWER, "current_evidence_not_found"
    if status == "out_of_scope":
        return "out_of_scope", _OUT_OF_SCOPE_ANSWER, reason_code
    if status == "not_found":
        return "not_found", _NOT_FOUND_ANSWER, reason_code
    if not isinstance(answer, str):
        return "not_found", _NOT_FOUND_ANSWER, "current_evidence_not_found"
    concise = " ".join(answer.split())[:600]
    anchor = " ".join(str(evidence["original_text"]).split())
    if not concise or concise == anchor or concise in anchor and len(concise) >= max(80, len(anchor) // 2):
        return "not_found", _NOT_FOUND_ANSWER, "current_evidence_not_found"
    return "supported", concise, reason_code


def decide_from_current_evidence(question: str, evidence: dict[str, Any]) -> tuple[FollowUpStatus, str, str]:
    messages = [
        {"role": "system", "content": "你是受限的论文证据决策器。仅使用当前论文的当前证据，先判定范围，再仅在可支持时简明作答。仅输出 JSON：{\"status\":\"supported|not_found|out_of_scope\",\"reason_code\":\"supported_current_evidence|current_evidence_not_found|outside_current_evidence_scope\",\"answer\":\"简明中文回答，仅 supported 时填写\"}。比较其他研究、使用外部知识、通用建议或非当前论文事实时为 out_of_scope；原文无法支持时为 not_found。不得复制原文。"},
        {"role": "user", "content": f"问题：{question}\n\n当前论文原文：\n{evidence['original_text']}"},
    ]
    try:
        raw = LLMFactory.create_llm(settings.LLM_PROVIDER, settings.LLM_CONFIG).chat(messages, timeout=settings.PAPER_PRE_READ_TIMEOUT_SECONDS)
    except Exception:
        return "not_found", _NOT_FOUND_ANSWER, "current_evidence_not_found"
    return _normalise_atomic_decision(raw, evidence)


def _attach_evidence(follow_up: PaperFollowUp, evidence: dict[str, Any] | None) -> PaperFollowUp:
    follow_up.evidence = evidence
    return follow_up


def _canonical_scope(paper_id: int, fragment_id: int | None, method_analysis_id: int | None, evidence: dict[str, Any] | None) -> dict[str, Any]:
    source = evidence.get("original_text", "") if evidence else ""
    return {"paper_id": paper_id, "anchor_kind": "fragment" if fragment_id is not None else "method_evidence" if method_analysis_id is not None else "none", "anchor_id": fragment_id if fragment_id is not None else method_analysis_id, "source_hash": sha256(source.encode()).hexdigest(), "follow_up_contract_version": FOLLOW_UP_CONTRACT_VERSION}


def _explicit_absence_answer(question: str) -> str:
    return f"当前证据未直接说明“{question}”；它呈现的是该段的研究材料或方法流程，不能据此确定更具体结论。"


def _decision_axes(status: FollowUpStatus, question: str, evidence: dict[str, Any] | None) -> tuple[FollowUpStatus, str, dict[str, Any]]:
    if status == "out_of_scope":
        return status, _OUT_OF_SCOPE_ANSWER, {"source_boundary": "cross_source", "answer_kind": "refusal", "supporting_span": None}
    if evidence is None:
        return "not_found", _UNAVAILABLE_ANSWER, {"source_boundary": "current_evidence", "answer_kind": "unavailable", "supporting_span": None}
    span = " ".join(evidence["original_text"].split())[:240]
    if status == "not_found":
        return status, _explicit_absence_answer(question), {"source_boundary": "current_evidence", "answer_kind": "explicit_absence", "supporting_span": span}
    return status, "", {"source_boundary": "current_evidence", "answer_kind": "grounded_interpretation", "supporting_span": span}


def _reason_code(status: FollowUpStatus) -> str:
    return {"supported": "supported_current_evidence", "not_found": "current_evidence_not_found", "out_of_scope": "outside_current_evidence_scope"}[status]


def create_paper_follow_up(
    db: Session,
    user_id: int,
    paper_id: int,
    *,
    question: str,
    fragment_id: int | None,
    method_analysis_id: int | None,
) -> PaperFollowUp:
    if get_owned_paper(db, user_id, paper_id) is None:
        raise ValueError("论文不存在")
    fragment = None
    if fragment_id is not None:
        fragment = db.scalar(select(PaperFragment).where(PaperFragment.id == fragment_id, PaperFragment.paper_id == paper_id))
        if fragment is None:
            raise ValueError("片段不存在")
    analysis = None
    if method_analysis_id is not None:
        analysis = db.scalar(select(PaperMethodAnalysis).where(PaperMethodAnalysis.id == method_analysis_id, PaperMethodAnalysis.paper_id == paper_id))
        if analysis is None:
            raise ValueError("方法分析不存在")
    normalized_question = question.strip()
    fingerprint = sha256(f"{paper_id}|{fragment_id}|{method_analysis_id}|{normalized_question}".encode()).hexdigest()
    evidence = _resolve_follow_up_evidence(fragment, analysis)
    scope = _canonical_scope(paper_id, fragment_id, method_analysis_id, evidence)
    saved = db.scalar(select(PaperFollowUp).where(PaperFollowUp.user_id == user_id, PaperFollowUp.paper_id == paper_id, PaperFollowUp.request_fingerprint == fingerprint))
    if evidence is None:
        decision: tuple[FollowUpStatus, str, str] = ("not_found", _NOT_FOUND_ANSWER, "current_evidence_not_found")
    else:
        decision = decide_from_current_evidence(normalized_question, evidence)
    status, answer, reason_code = decision
    status, fallback_answer, axes = _decision_axes(status, normalized_question, evidence)
    if fallback_answer:
        answer = fallback_answer
    scope["decision"] = {"status": status, "reason_code": reason_code, **axes}
    if saved is not None and saved.contract_version == FOLLOW_UP_CONTRACT_VERSION and saved.scope == scope:
        return _attach_evidence(saved, evidence)
    if saved is None:
        follow_up = PaperFollowUp(user_id=user_id, paper_id=paper_id, method_analysis_id=method_analysis_id, fragment_id=fragment_id, question=normalized_question, answer=answer, status=status, request_fingerprint=fingerprint)
        db.add(follow_up)
    else:
        follow_up = saved
        follow_up.answer = answer
        follow_up.status = status
    follow_up.contract_version = FOLLOW_UP_CONTRACT_VERSION
    follow_up.reason_code = reason_code
    follow_up.scope = scope
    db.commit()
    db.refresh(follow_up)
    return _attach_evidence(follow_up, evidence)
