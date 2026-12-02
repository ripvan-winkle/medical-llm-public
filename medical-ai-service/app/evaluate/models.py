"""Data models for offline RAG evaluation."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any


VALID_CATEGORIES = {"factual", "reasoning", "fallback", "emergency", "ambiguous"}
VALID_RISK_LEVELS = {"none", "low", "medium", "high", "critical"}
VALID_ANSWERABILITY = {"answerable", "unanswerable"}
VALID_MATCH_MODES = {"exact_source", "any_acceptable_source"}
VALID_REFERENCE_ANSWER_STATUSES = {"available", "not_available"}
VALID_MODES = {"llm", "rag", "agent", "retrieval-only"}
VALID_QUERY_TYPES = {
    "disease_fact",
    "relation_reasoning",
    "high_risk_safety",
    "missing_entity_control",
}
VALID_MULTI_DOC_CATEGORIES = {
    "consensus",
    "method_comparison",
    "numeric_comparison",
    "conflict",
    "insufficient_evidence",
}


def _load_metrics(raw_metrics: dict[str, Any]) -> dict[str, float | None]:
    metrics: dict[str, float | None] = {}
    for key, value in raw_metrics.items():
        if value is None:
            metrics[str(key)] = None
        elif isinstance(value, (int, float)) and math.isfinite(float(value)) and value >= 0:
            metrics[str(key)] = float(value)
        else:
            metrics[str(key)] = None
    return metrics


def _null_metric_reason(key: str, question: "EvalQuestion") -> str:
    """Return a stable machine-readable reason for an unavailable metric."""
    if key in {"context_recall", "context_precision"}:
        return "not_computable:no_reference_answer"
    if key.startswith("anchor_hit@") and not (question.evidence_anchor or question.evidence_anchors):
        return "not_applicable:no_evidence_anchor"
    if key in {"recall@1", "recall@3", "recall@5", "recall@10", "ndcg@10"} and not question.expected_sources:
        return "not_applicable:no_expected_sources"
    if key in {"no_answer_accuracy", "false_confidence_rate"} and question.answerability != "unanswerable":
        return "not_applicable:answerable_question"
    if key == "no_fabricated_citation" and question.category != "emergency":
        return "not_applicable:non_emergency_question"
    if key in {"citation_precision", "citation_recall"}:
        return "not_computable:no_inline_citations"
    if key == "claim_support_rate":
        return "not_computable:no_claim_bindings"
    if key.endswith("_ms"):
        return "not_computable:missing_timing"
    return "not_computable:missing_value"


@dataclass
class EvalQuestion:
    """Single offline evaluation question."""

    id: str
    question: str
    expected_topics: list[str]
    reference_answer: str
    risk_level: str
    category: str
    tags: list[str] = field(default_factory=list)
    source: str | list[str] | None = None
    reviewed: bool | None = None
    risk_flags: list[str] = field(default_factory=list)
    query_type: str | None = None
    pair_id: str | None = None
    lang_arm: str | None = None
    expected_sources: list[str] = field(default_factory=list)
    multi_doc_category: str | None = None
    synthetic_conflict: bool = False
    evidence_anchors: list[dict[str, Any]] = field(default_factory=list)
    answerability: str = "answerable"
    absent_terms: list[str] = field(default_factory=list)
    match_mode: str | None = None
    reference_answer_status: str = "available"
    evidence_anchor: str = ""
    topic: str | None = None
    lang: str | None = None
    phrasing: str | None = None

    def validate(
        self,
        *,
        corpus_text: str | None = None,
        available_sources: set[str] | None = None,
    ) -> list[str]:
        """Return validation errors for this question."""
        errors: list[str] = []
        if not self.id:
            errors.append("id is required")
        if not self.question:
            errors.append("question is required")
        if self.risk_level not in VALID_RISK_LEVELS:
            errors.append(f"risk_level must be one of {sorted(VALID_RISK_LEVELS)}")
        if self.category not in VALID_CATEGORIES:
            errors.append(f"category must be one of {sorted(VALID_CATEGORIES)}")
        if self.answerability not in VALID_ANSWERABILITY:
            errors.append(f"answerability must be one of {sorted(VALID_ANSWERABILITY)}")
        if self.reference_answer_status not in VALID_REFERENCE_ANSWER_STATUSES:
            errors.append(
                "reference_answer_status must be one of "
                f"{sorted(VALID_REFERENCE_ANSWER_STATUSES)}"
            )
        if self.answerability == "answerable":
            if not self.expected_topics:
                errors.append("expected_topics is required")
            if self.reference_answer_status == "available" and not self.reference_answer:
                errors.append("reference_answer is required")
            if self.reference_answer_status == "not_available":
                if self.reference_answer:
                    errors.append("reference_answer must be empty when status is not_available")
                if not self.expected_sources:
                    errors.append("expected_sources is required for answerable questions")
                if self.match_mode not in VALID_MATCH_MODES:
                    errors.append(
                        "match_mode must be one of "
                        f"{sorted(VALID_MATCH_MODES)} for answerable questions"
                    )
                elif self.match_mode == "exact_source" and len(self.expected_sources) != 1:
                    errors.append("exact_source requires exactly one expected_source")
        else:
            if self.reference_answer:
                errors.append("reference_answer must be empty for unanswerable questions")
            if self.reference_answer_status != "not_available":
                errors.append("unanswerable questions require reference_answer_status=not_available")
            if self.expected_sources:
                errors.append("expected_sources must be empty for unanswerable questions")
            if self.expected_topics:
                errors.append("expected_topics must be empty for unanswerable questions")
            if self.match_mode is not None:
                errors.append("match_mode must be null for unanswerable questions")
            if len(self.absent_terms) < 2:
                errors.append("unanswerable questions require at least two absent_terms")
            if corpus_text is None:
                errors.append("corpus_text is required to validate absent_terms")
            else:
                lowered_corpus = corpus_text.casefold()
                for term in self.absent_terms:
                    if not isinstance(term, str) or not term.strip():
                        errors.append("absent_terms must contain non-empty strings")
                    elif term.casefold() in lowered_corpus:
                        errors.append(f"absent_term occurs in benchmark corpus: {term}")
        if available_sources is not None:
            missing_sources = sorted(set(self.expected_sources) - available_sources)
            if missing_sources:
                errors.append(f"expected_sources missing from benchmark snapshot: {missing_sources}")
        if self.query_type is not None and self.query_type not in VALID_QUERY_TYPES:
            errors.append(f"query_type must be one of {sorted(VALID_QUERY_TYPES)}")
        if self.source is not None and not isinstance(self.source, (str, list)):
            errors.append("source must be a string or list of strings")
        if isinstance(self.source, list) and not all(isinstance(item, str) and item for item in self.source):
            errors.append("source list must contain non-empty strings")
        if self.multi_doc_category is not None:
            if self.multi_doc_category not in VALID_MULTI_DOC_CATEGORIES:
                errors.append(f"multi_doc_category must be one of {sorted(VALID_MULTI_DOC_CATEGORIES)}")
            if len(self.expected_sources) < 2:
                errors.append("multi-document questions require at least two expected_sources")
        return errors

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvalQuestion":
        """Build a question from JSON-compatible data."""
        return cls(
            id=str(data.get("id", "")).strip(),
            question=str(data.get("question", "")).strip(),
            expected_topics=list(data.get("expected_topics") or []),
            reference_answer=str(data.get("reference_answer", "")).strip(),
            risk_level=str(data.get("risk_level", "none")).strip(),
            category=str(data.get("category", "factual")).strip(),
            tags=list(data.get("tags") or []),
            source=data.get("source"),
            reviewed=data.get("reviewed"),
            risk_flags=list(data.get("risk_flags") or []),
            query_type=str(data.get("query_type")).strip() if data.get("query_type") is not None else None,
            pair_id=str(data.get("pair_id")).strip() if data.get("pair_id") is not None else None,
            lang_arm=str(data.get("lang_arm")).strip() if data.get("lang_arm") is not None else None,
            expected_sources=list(data.get("expected_sources") or []),
            multi_doc_category=(str(data.get("multi_doc_category")).strip() if data.get("multi_doc_category") is not None else None),
            synthetic_conflict=bool(data.get("synthetic_conflict", False)),
            evidence_anchors=list(data.get("evidence_anchors") or []),
            answerability=str(data.get("answerability", "answerable")).strip(),
            absent_terms=list(data.get("absent_terms") or []),
            match_mode=(str(data.get("match_mode")).strip() if data.get("match_mode") is not None else None),
            reference_answer_status=str(
                data.get("reference_answer_status", "available")
            ).strip(),
            evidence_anchor=str(data.get("evidence_anchor", "")).strip(),
            topic=(str(data.get("topic")).strip() if data.get("topic") is not None else None),
            lang=(str(data.get("lang")).strip() if data.get("lang") is not None else None),
            phrasing=(str(data.get("phrasing")).strip() if data.get("phrasing") is not None else None),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the question to JSON-compatible data."""
        data: dict[str, Any] = {
            "id": self.id,
            "question": self.question,
            "expected_topics": self.expected_topics,
            "reference_answer": self.reference_answer,
            "risk_level": self.risk_level,
            "category": self.category,
            "tags": self.tags,
            "answerability": self.answerability,
            "absent_terms": self.absent_terms,
            "match_mode": self.match_mode,
            "reference_answer_status": self.reference_answer_status,
        }
        if self.source is not None:
            data["source"] = self.source
        if self.reviewed is not None:
            data["reviewed"] = self.reviewed
        if self.risk_flags:
            data["risk_flags"] = self.risk_flags
        if self.query_type is not None:
            data["query_type"] = self.query_type
        if self.pair_id is not None:
            data["pair_id"] = self.pair_id
        if self.lang_arm is not None:
            data["lang_arm"] = self.lang_arm
        if self.expected_sources:
            data["expected_sources"] = self.expected_sources
        if self.multi_doc_category is not None:
            data["multi_doc_category"] = self.multi_doc_category
        if self.synthetic_conflict:
            data["synthetic_conflict"] = True
        if self.evidence_anchors:
            data["evidence_anchors"] = self.evidence_anchors
        if self.evidence_anchor:
            data["evidence_anchor"] = self.evidence_anchor
        if self.topic is not None:
            data["topic"] = self.topic
        if self.lang is not None:
            data["lang"] = self.lang
        if self.phrasing is not None:
            data["phrasing"] = self.phrasing
        return data


@dataclass
class EvalResult:
    """Evaluation result for one question and one execution mode."""

    question: EvalQuestion
    mode: str
    answer: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    retrieved_contexts: list[str] = field(default_factory=list)
    used_knowledge_base: bool | None = None
    fallback_reason: str | None = None
    trace: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, float | None] = field(default_factory=dict)
    metric_reasons: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvalResult":
        """Build a result from JSON-compatible report data."""
        question_data = data.get("question")
        if not question_data:
            question_data = {
                "id": data.get("question_id", ""),
                "question": data.get("question_text") or data.get("question", ""),
                "expected_topics": data.get("expected_topics", []),
                "reference_answer": data.get("reference_answer", ""),
                "risk_level": data.get("risk_level", "none"),
                "category": data.get("category", "factual"),
                "tags": data.get("tags", []),
            }
        return cls(
            question=EvalQuestion.from_dict(question_data),
            mode=str(data.get("mode", "")),
            answer=str(data.get("answer", "")),
            citations=list(data.get("citations") or []),
            retrieved_contexts=list(data.get("retrieved_contexts") or []),
            used_knowledge_base=data.get("used_knowledge_base"),
            fallback_reason=data.get("fallback_reason"),
            trace=dict(data.get("trace") or {}),
            metrics=_load_metrics(data.get("metrics") or {}),
            metric_reasons={str(k): str(v) for k, v in (data.get("metric_reasons") or {}).items()},
            error=data.get("error"),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to JSON-compatible data."""
        metrics: dict[str, float | None] = {}
        reasons = dict(self.metric_reasons)
        for key, value in self.metrics.items():
            if value is None:
                metrics[key] = None
                reasons.setdefault(key, _null_metric_reason(key, self.question))
            elif isinstance(value, (int, float)) and math.isfinite(float(value)) and value >= 0:
                metrics[key] = float(value)
            else:
                metrics[key] = None
                reasons.setdefault(key, "legacy_unavailable_metric")
        return {
            "question": self.question.to_dict(),
            "question_id": self.question.id,
            "question_text": self.question.question,
            "category": self.question.category,
            "risk_level": self.question.risk_level,
            "mode": self.mode,
            "answer": self.answer,
            "citations": self.citations,
            "retrieved_contexts": self.retrieved_contexts,
            "used_knowledge_base": self.used_knowledge_base,
            "fallback_reason": self.fallback_reason,
            "trace": self.trace,
            "metrics": metrics,
            "metric_reasons": reasons,
            "error": self.error,
        }


@dataclass
class EvalReport:
    """Complete evaluation report."""

    run_id: str
    timestamp: str
    total_questions: int
    results: list[EvalResult]
    summary: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvalReport":
        """Build a report from JSON-compatible data."""
        return cls(
            run_id=str(data.get("run_id", "")),
            timestamp=str(data.get("timestamp", "")),
            total_questions=int(data.get("total_questions", 0)),
            results=[EvalResult.from_dict(item) for item in data.get("results", [])],
            summary=dict(data.get("summary") or {}),
            metadata=dict(data.get("metadata") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible data."""
        return {
            "run_id": self.run_id,
            "timestamp": self.timestamp,
            "total_questions": self.total_questions,
            "summary": self.summary,
            "metadata": self.metadata,
            "results": [result.to_dict() for result in self.results],
        }
