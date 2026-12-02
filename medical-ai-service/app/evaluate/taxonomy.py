"""Deterministic bad-case taxonomy for evaluation reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.evaluate.models import EvalReport, EvalResult


TAXONOMY_CATEGORIES = (
    "retrieval_miss",
    "ranking_failure",
    "chunking_break",
    "threshold_filter",
    "citation_error",
    "unsupported_claim",
    "false_confidence",
)


def _metric(result: EvalResult, name: str) -> float | None:
    value = result.metrics.get(name)
    return float(value) if isinstance(value, (int, float)) else None


def _sources(items: list[dict[str, Any]]) -> set[str]:
    return {str(item.get("filename") or "").strip() for item in items if str(item.get("filename") or "").strip()}


def _is_chunking_arm(report: EvalReport) -> bool:
    snapshot = report.metadata.get("kb_snapshot") or {}
    collection = str(snapshot.get("collection_name") or "")
    return any(collection.endswith(suffix) for suffix in ("ragbench_c1000", "ragbench_c500", "ragbench_c250")) or "chunk_size" in report.metadata


def classify_result(result: EvalResult, report: EvalReport, evidence_path: str) -> list[dict[str, str]]:
    """Return all deterministic taxonomy labels applicable to one result."""
    labels: list[dict[str, str]] = []
    recall10 = _metric(result, "recall@10")
    recall3 = _metric(result, "recall@3")
    anchor10 = _metric(result, "anchor_hit@10")
    source_hit_final = _metric(result, "source_hit_final")
    if recall10 == 0.0:
        labels.append({"category": "retrieval_miss", "reason": "recall@10=0"})
    if recall10 == 1.0 and (recall3 == 0.0 or source_hit_final == 0.0):
        labels.append({"category": "ranking_failure", "reason": "recall@10=1 with recall@3=0 or final source miss"})
    if _is_chunking_arm(report) and recall10 is not None and recall10 > 0 and anchor10 == 0.0:
        labels.append({"category": "chunking_break", "reason": "source hit but anchor_hit@10=0 on chunking arm"})

    expected = set(result.question.expected_sources)
    candidates = _sources(list((result.trace or {}).get("retrieval_candidates") or []))
    displayed = _sources(result.citations)
    summary = (result.trace or {}).get("retrieval_summary") or {}
    if expected and candidates & expected and not displayed & expected and summary.get("fallback_reason") == "below_display_threshold":
        labels.append({"category": "threshold_filter", "reason": "candidate hit was removed before display"})

    citation_precision = _metric(result, "citation_precision")
    if citation_precision is not None and citation_precision < 1.0:
        labels.append({"category": "citation_error", "reason": "inline citation points outside expected_sources"})

    bindings = [item for item in ((result.trace or {}).get("claim_support") or []) if isinstance(item, dict)]
    if any(item.get("support") in {"unsupported", "unknown"} for item in bindings) or (
        result.answer.strip() and result.used_knowledge_base and not bindings
    ):
        labels.append({"category": "unsupported_claim", "reason": "claim binding is unsupported/unknown or absent"})

    if result.question.answerability == "unanswerable" and result.used_knowledge_base is True:
        labels.append({"category": "false_confidence", "reason": "unanswerable question used knowledge base"})
    return labels


def build_taxonomy(report: EvalReport, evidence_path: str = "") -> dict[str, Any]:
    categories: dict[str, dict[str, Any]] = {
        category: {"count": 0, "question_ids": [], "items": []}
        for category in TAXONOMY_CATEGORIES
    }
    for result in sorted(report.results, key=lambda item: (item.question.id, item.mode)):
        for label in classify_result(result, report, evidence_path):
            category = categories[label["category"]]
            item = {
                "question_id": result.question.id,
                "mode": result.mode,
                "reason": label["reason"],
                "evidence_path": evidence_path,
            }
            category["count"] += 1
            category["question_ids"].append(result.question.id)
            category["items"].append(item)
    return {
        "run_id": report.run_id,
        "evidence_path": evidence_path,
        "categories": categories,
    }


def render_taxonomy_markdown(taxonomy: dict[str, Any]) -> str:
    lines = [
        "# RAG bad-case taxonomy",
        "",
        f"**run_id**: {taxonomy.get('run_id', '')}",
        f"**evidence**: `{taxonomy.get('evidence_path', '')}`",
        "",
        "| Category | Count | Question IDs |",
        "|---|---:|---|",
    ]
    for category in TAXONOMY_CATEGORIES:
        item = taxonomy.get("categories", {}).get(category, {})
        lines.append(f"| {category} | {item.get('count', 0)} | {', '.join(item.get('question_ids', [])) or '-'} |")
    lines.extend(["", "## Evidence", ""])
    for category in TAXONOMY_CATEGORIES:
        for item in taxonomy.get("categories", {}).get(category, {}).get("items", []):
            lines.append(f"- `{category}` `{item['question_id']}`: {item['reason']} — `{item['evidence_path']}`")
    return "\n".join(lines) + "\n"


def generate_taxonomy_reports(report_path: str | Path, output_dir: str | Path) -> tuple[str, str]:
    report_path = Path(report_path)
    report = EvalReport.from_dict(json.loads(report_path.read_text(encoding="utf-8")))
    taxonomy = build_taxonomy(report, str(report_path))
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    json_path = output / f"taxonomy_{report.run_id}.json"
    md_path = output / f"taxonomy_{report.run_id}.md"
    json_path.write_text(json.dumps(taxonomy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_taxonomy_markdown(taxonomy), encoding="utf-8")
    return str(json_path), str(md_path)
