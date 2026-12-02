"""Dataset loading and candidate extraction for RAG evaluation."""

from __future__ import annotations

import json
import random
from dataclasses import replace
from hashlib import sha256
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from app.evaluate.models import EvalQuestion, VALID_CATEGORIES, VALID_RISK_LEVELS


def apply_query_variant(questions: list[EvalQuestion], variant: str) -> list[EvalQuestion]:
    """Return deterministic query variants from paired zh/en evaluation rows."""
    if variant not in {"original", "translated", "bilingual"}:
        raise ValueError(f"unsupported query variant: {variant}")
    pairs: dict[str, dict[str, EvalQuestion]] = {}
    for question in questions:
        if not question.pair_id or question.lang_arm not in {"zh", "en"}:
            raise ValueError(f"question {question.id} lacks paired zh/en metadata")
        pairs.setdefault(question.pair_id, {})[question.lang_arm] = question

    transformed: list[EvalQuestion] = []
    for pair_id in sorted(pairs):
        pair = pairs[pair_id]
        if "zh" not in pair:
            raise ValueError(f"pair {pair_id} missing zh arm")
        if "en" not in pair:
            raise ValueError(f"pair {pair_id} missing en arm")
        zh_question, en_question = pair["zh"], pair["en"]
        if variant == "original":
            transformed.append(zh_question)
        elif variant == "translated":
            transformed.append(replace(zh_question, question=en_question.question))
        else:
            transformed.append(replace(zh_question, question=f"{zh_question.question}\n\n{en_question.question}"))
    return transformed


def compute_dataset_fingerprint(path: str | Path) -> dict[str, Any]:
    """Return the content hash and stable question-ID contract for a dataset."""
    dataset_path = Path(path)
    content = dataset_path.read_bytes()
    questions = load_eval_dataset(dataset_path, validate=False)
    return {
        "dataset_path": str(dataset_path),
        "dataset_sha256": sha256(content).hexdigest(),
        "question_ids": sorted(question.id for question in questions),
    }


def load_corpus_snapshot(
    path: str | Path,
    *,
    source_filenames: set[str] | None = None,
) -> tuple[str, set[str]]:
    """Load corpus text and source filenames for contract validation."""
    snapshot = json.loads(Path(path).read_text(encoding="utf-8"))
    papers = snapshot.get("papers")
    if not isinstance(papers, list):
        raise ValueError(f"{path} must contain a papers list")
    available_sources = {
        f"{str(paper.get('pmcid', '')).strip()}.txt"
        for paper in papers
        if str(paper.get("pmcid", "")).strip()
    }
    selected_sources = source_filenames or available_sources
    corpus_text = "\n".join(
        str(paper.get("body_text", ""))
        for paper in papers
        if f"{str(paper.get('pmcid', '')).strip()}.txt" in selected_sources
    )
    return corpus_text, available_sources


def load_eval_dataset(
    path: str | Path,
    *,
    validate: bool = True,
    corpus_text: str | None = None,
    available_sources: set[str] | None = None,
) -> list[EvalQuestion]:
    """Load evaluation questions from a JSONL file."""
    dataset_path = Path(path)
    questions: list[EvalQuestion] = []
    errors: list[str] = []

    with dataset_path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{dataset_path}:{line_number} invalid JSON: {exc}") from exc

            question = EvalQuestion.from_dict(data)
            if validate:
                for error in question.validate(
                    corpus_text=corpus_text,
                    available_sources=available_sources,
                ):
                    errors.append(f"{dataset_path}:{line_number} {question.id}: {error}")
            questions.append(question)

    if errors:
        preview = "\n".join(errors[:20])
        extra = "" if len(errors) <= 20 else f"\n... and {len(errors) - 20} more"
        raise ValueError(f"Evaluation dataset validation failed:\n{preview}{extra}")
    return questions


def validate_eval_dataset(
    questions: list[EvalQuestion],
    *,
    corpus_text: str | None = None,
    available_sources: set[str] | None = None,
) -> dict[str, Any]:
    """Return dataset validation statistics."""
    category_counts = Counter(question.category for question in questions)
    risk_counts = Counter(question.risk_level for question in questions)
    answerability_counts = Counter(question.answerability for question in questions)
    invalid: list[dict[str, Any]] = []
    duplicate_ids: list[str] = []
    seen_ids: set[str] = set()

    for question in questions:
        if question.id in seen_ids:
            duplicate_ids.append(question.id)
        seen_ids.add(question.id)
        errors = question.validate(
            corpus_text=corpus_text,
            available_sources=available_sources,
        )
        if errors:
            invalid.append({"id": question.id, "errors": errors})

    missing_categories = sorted(VALID_CATEGORIES - set(category_counts))
    unknown_categories = sorted(set(category_counts) - VALID_CATEGORIES)
    unknown_risk_levels = sorted(set(risk_counts) - VALID_RISK_LEVELS)

    return {
        "total": len(questions),
        "category_counts": dict(sorted(category_counts.items())),
        "risk_counts": dict(sorted(risk_counts.items())),
        "answerability_counts": dict(sorted(answerability_counts.items())),
        "invalid_count": len(invalid),
        "invalid": invalid,
        "duplicate_ids": duplicate_ids,
        "missing_categories": missing_categories,
        "unknown_categories": unknown_categories,
        "unknown_risk_levels": unknown_risk_levels,
    }


def export_eval_subset(
    dataset_path: str | Path,
    output_path: str | Path,
    *,
    sample: int,
    seed: int,
) -> list[EvalQuestion]:
    """Export a deterministic sampled subset from an evaluation JSONL dataset."""
    questions = load_eval_dataset(dataset_path)
    if sample <= 0:
        raise ValueError("sample must be greater than 0")
    if sample > len(questions):
        raise ValueError(f"sample {sample} exceeds dataset size {len(questions)}")

    rng = random.Random(seed)
    subset = rng.sample(questions, sample)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as file:
        for question in subset:
            file.write(json.dumps(question.to_dict(), ensure_ascii=False) + "\n")
    return subset


def generate_candidate_questions(
    processed_dir: str | Path,
    limit: int = 100,
    *,
    output_path: str | Path | None = None,
    similarity_threshold: float = 0.9,
) -> list[dict[str, Any]]:
    """Extract candidate QA pairs from processed medical dataset chunks."""
    processed_path = Path(processed_dir)
    candidates: list[dict[str, Any]] = []
    seen_questions: list[str] = []

    for file_path in sorted(processed_path.glob("*.chunks.jsonl")):
        with file_path.open("r", encoding="utf-8") as file:
            for line in file:
                if len(candidates) >= limit:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue

                metadata = record.get("metadata") or {}
                question_text = str(metadata.get("question") or "").strip()
                answer = str(metadata.get("answer") or "").strip()
                if not question_text:
                    continue
                if _is_duplicate_question(question_text, seen_questions, similarity_threshold):
                    continue

                risk_flags = list(metadata.get("risk_flags") or [])
                candidate = {
                    "id": f"candidate-{len(candidates) + 1:04d}",
                    "question": question_text,
                    "expected_topics": _topics_from_question(question_text),
                    "reference_answer": answer,
                    "risk_level": _risk_level_from_flags(risk_flags),
                    "category": _category_from_record(answer, risk_flags),
                    "tags": _topics_from_question(question_text)[:3],
                    "risk_flags": risk_flags,
                    "source": metadata.get("source_dataset") or metadata.get("dataset_key") or file_path.stem,
                    "reviewed": False,
                }
                candidates.append(candidate)
                seen_questions.append(question_text)
        if len(candidates) >= limit:
            break

    if output_path is not None:
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8") as file:
            for candidate in candidates:
                file.write(json.dumps(candidate, ensure_ascii=False) + "\n")

    return candidates


def _is_duplicate_question(text: str, seen: list[str], threshold: float) -> bool:
    return any(SequenceMatcher(None, text, item).ratio() >= threshold for item in seen)


def _risk_level_from_flags(risk_flags: list[str]) -> str:
    if "emergency" in risk_flags:
        return "critical"
    if "dosage" in risk_flags:
        return "high"
    if "infectious" in risk_flags or "pregnancy_child" in risk_flags:
        return "medium"
    return "low"


def _category_from_record(answer: str, risk_flags: list[str]) -> str:
    if not answer:
        return "fallback"
    if "emergency" in risk_flags:
        return "emergency"
    return "factual"


def _topics_from_question(question: str) -> list[str]:
    separators = "，。！？、：:；;（）() "
    words: list[str] = []
    current = ""
    for char in question:
        if char in separators:
            if current:
                words.append(current)
                current = ""
        else:
            current += char
    if current:
        words.append(current)
    return [word[:12] for word in words if len(word) >= 2][:5]


if __name__ == "__main__":
    default_path = Path(__file__).resolve().parents[3] / "data" / "eval" / "medical_rag_eval_zh.jsonl"
    stats = validate_eval_dataset(load_eval_dataset(default_path))
    print(json.dumps(stats, ensure_ascii=False, indent=2))
