"""Generate V3.13 AIDD answer samples and compile human claim reviews."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.evaluate.aidd_hit_diagnosis import (
    DEFAULT_DATASET,
    DEFAULT_SNAPSHOT,
    EvalDataset,
    _identity_for_user_id,
    _snapshot_id,
    load_dataset,
)


SERVICE_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = SERVICE_ROOT.parent
DEFAULT_ANSWER_REPORT = PROJECT_ROOT / "data/eval/reports/v313/aidd-answer-diagnosis.json"
DEFAULT_CLAIM_TEMPLATE = PROJECT_ROOT / "data/eval/reports/v313/aidd-claim-review.jsonl"
VALID_CLAIM_LABELS = {
    "fully_supported",
    "partially_supported",
    "unsupported",
    "reasonable_synthesis",
    "citation_mismatch",
    "evidence_exists_but_display_unusable",
    "answer_too_vague_or_short",
    "fallback_contamination",
}


def _citation_dict(citation: Any) -> dict[str, Any]:
    if hasattr(citation, "to_dict"):
        return citation.to_dict()
    if isinstance(citation, dict):
        return citation
    return {"metadata": getattr(citation, "metadata", {})}


def _citation_pmcids(citations: list[dict[str, Any]]) -> list[str]:
    pmcids: list[str] = []
    for citation in citations:
        value = str((citation.get("metadata") or {}).get("pmcid") or citation.get("pmcid") or "").strip()
        if value and value not in pmcids:
            pmcids.append(value)
    return pmcids


async def run_batch(
    service: Any,
    questions: list[dict[str, Any]],
    *,
    user_id: int,
    team_value: str,
    role: str,
    collection: str,
    per_question_timeout: float = 180.0,
) -> dict[str, Any]:
    if per_question_timeout <= 0:
        raise ValueError("per_question_timeout must be positive")
    total = len(questions)
    print(
        f"[aidd-answer-diagnosis] generating {total} answers "
        f"(collection={collection}, timeout={per_question_timeout:.0f}s/question)",
        file=sys.stderr,
        flush=True,
    )
    rows: list[dict[str, Any]] = []
    for index, question in enumerate(questions, start=1):
        question_text = str(question["question"])
        qid = str(question["id"])
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(
                service.query(
                    question_text,
                    user_id=user_id,
                    team_value=team_value,
                    role=role,
                    collection=collection,
                ),
                timeout=per_question_timeout,
            )
            citations = [_citation_dict(citation) for citation in list(getattr(result, "citations", []) or [])]
            row = {
                **question,
                "answer": str(getattr(result, "answer", "")),
                "citations": citations,
                "citation_pmcids": _citation_pmcids(citations),
                "used_knowledge_base": bool(getattr(result, "used_knowledge_base", False)),
                "fallback_reason": getattr(result, "fallback_reason", None),
                "query_trace": {
                    "contextual_query": getattr(result, "contextual_query", None),
                    "rewritten_queries": list(getattr(result, "rewritten_queries", []) or []),
                    "retrieval_mode": getattr(result, "retrieval_mode", None),
                    "kg_attempted": bool(getattr(result, "kg_attempted", False)),
                    "kg_used": bool(getattr(result, "kg_used", False)),
                },
            }
            print(f"[{index}/{total}] {qid} answer_chars={len(row['answer'])} t={time.monotonic() - started:.1f}s", file=sys.stderr, flush=True)
        except Exception as exc:
            row = {
                **question,
                "answer": "",
                "citations": [],
                "citation_pmcids": [],
                "used_knowledge_base": False,
                "fallback_reason": None,
                "query_trace": {},
                "error": f"{type(exc).__name__}: {exc}",
            }
            print(f"[{index}/{total}] {qid} ERROR {type(exc).__name__} t={time.monotonic() - started:.1f}s", file=sys.stderr, flush=True)
        rows.append(row)
    return {
        "complete": bool(rows) and all("error" not in row for row in rows),
        "answers": rows,
        "summary": {
            "count": len(rows),
            "used_knowledge_base_count": sum(bool(row["used_knowledge_base"]) for row in rows),
            "fallback_count": sum(bool(row.get("fallback_reason")) for row in rows),
            "error_count": sum("error" in row for row in rows),
        },
    }


def write_claim_template(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "question_id": row["id"],
            "question": row["question"],
            "answer": row["answer"],
            "citation_pmcids": row["citation_pmcids"],
            "claims": [],
            "review_status": "pending_human_claim_split_and_label",
        }
        for row in report["answers"]
    ]
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return path


def _load_claim_annotations(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid annotation JSON at line {line_number}") from exc
        if not isinstance(row, dict) or not str(row.get("question_id") or "").strip() or not isinstance(row.get("claims"), list):
            raise ValueError(f"invalid claim annotation at line {line_number}")
        rows.append(row)
    return rows


def build_claim_report(samples_path: Path, annotations_path: Path) -> dict[str, Any]:
    samples = json.loads(samples_path.read_text(encoding="utf-8"))
    answers = samples.get("answers")
    if not isinstance(answers, list) or not answers:
        raise ValueError("answer samples are missing")
    answer_ids = {str(row.get("id")) for row in answers}
    annotations = _load_claim_annotations(annotations_path)
    annotation_ids = [str(row["question_id"]) for row in annotations]
    if len(annotation_ids) != len(set(annotation_ids)):
        raise ValueError("duplicate claim annotation question_id")
    if set(annotation_ids) != answer_ids:
        raise ValueError("claim annotations must cover every answer sample exactly once")
    claims: list[dict[str, Any]] = []
    for annotation in annotations:
        for claim in annotation["claims"]:
            if not isinstance(claim, dict):
                raise ValueError("invalid claim entry")
            label = claim.get("label")
            if label not in VALID_CLAIM_LABELS:
                raise ValueError(f"invalid claim label: {label}")
            text = str(claim.get("claim") or "").strip()
            if not text:
                raise ValueError("claim text must not be empty")
            claims.append({"question_id": annotation["question_id"], **claim})
    label_counts = {label: sum(claim["label"] == label for claim in claims) for label in sorted(VALID_CLAIM_LABELS)}
    return {
        "metadata": {"samples": str(samples_path), "annotations": str(annotations_path), "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        "summary": {"answer_count": len(answers), "claim_count": len(claims), "label_counts": {label: count for label, count in label_counts.items() if count}},
        "claims": claims,
    }


def _write_json(value: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    run_parser.add_argument("--collection", required=True)
    run_parser.add_argument("--user-id", type=int)
    run_parser.add_argument("--report", type=Path, default=DEFAULT_ANSWER_REPORT)
    run_parser.add_argument("--claim-template", type=Path, default=DEFAULT_CLAIM_TEMPLATE)
    run_parser.add_argument("--kb-snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    run_parser.add_argument("--kb-snapshot-id")
    run_parser.add_argument("--per-question-timeout", type=float, default=180.0)
    compile_parser = subparsers.add_parser("compile-claims")
    compile_parser.add_argument("--answers", type=Path, required=True)
    compile_parser.add_argument("--annotations", type=Path, required=True)
    compile_parser.add_argument("--report", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "compile-claims":
        _write_json(build_claim_report(args.answers, args.annotations), args.report)
        return 0
    dataset: EvalDataset = load_dataset(args.dataset)
    identity = _identity_for_user_id(args.user_id)
    from app.ai.rag.rag_service import rag_service

    report = asyncio.run(
        run_batch(rag_service, dataset.questions, user_id=identity.user_id, team_value=identity.team_value, role=identity.role, collection=args.collection, per_question_timeout=args.per_question_timeout)
    )
    report["metadata"] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": str(args.dataset),
        "dataset_sha256": dataset.sha256,
        "kb_snapshot_id": args.kb_snapshot_id or _snapshot_id(args.kb_snapshot),
        "collection": args.collection,
        "question_ids": [str(question["id"]) for question in dataset.questions],
    }
    _write_json(report, args.report)
    write_claim_template(report, args.claim_template)
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
