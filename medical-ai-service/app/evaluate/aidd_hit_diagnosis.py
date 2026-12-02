"""Batch retrieval hit diagnosis for the frozen V3.13 AIDD evaluation set."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from app.evaluate.identity import EvaluationIdentity, load_evaluation_identity


SERVICE_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = SERVICE_ROOT.parent
DEFAULT_DATASET = PROJECT_ROOT / "data/eval/v313_aidd_eval.jsonl"
DEFAULT_REPORT = PROJECT_ROOT / "data/eval/reports/v313/aidd-hit-diagnosis.json"
DEFAULT_SNAPSHOT = PROJECT_ROOT / "data/corpus/aidd_target_discovery_v313/frozen/snapshot.json"
DEFAULT_DIAGNOSTIC_TOP_K = 50
REQUIRED_FIELDS = {
    "id",
    "question",
    "lang",
    "expected_pmcid",
    "acceptable_pmcids",
    "evidence_anchor",
    "topic",
    "sentinel",
    "known_gap",
    "phrasing",
    "acceptance_mode",
}
VALID_PHRASINGS = {"specific", "broad"}
VALID_ACCEPTANCE_MODES = {"exact_pmcid", "any_relevant_hit"}


@dataclass(frozen=True)
class EvalDataset:
    path: Path
    questions: list[dict[str, Any]]
    sha256: str


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_v313_diagnostics_collector() -> Callable[..., Awaitable[dict[str, Any]]]:
    script_path = SERVICE_ROOT / "scripts" / "archive" / "v313" / "ingest_v313_aidd_corpus.py"
    spec = importlib.util.spec_from_file_location("v313_ingest_diagnostics", script_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load V3.13 diagnostics script: {script_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.collect_rag_probe_diagnostics


def load_dataset(path: Path | str) -> EvalDataset:
    path = Path(path)
    questions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"cannot read evaluation dataset: {path}") from exc
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON at line {line_number}") from exc
        if not isinstance(row, dict) or not REQUIRED_FIELDS <= row.keys():
            raise ValueError(f"invalid evaluation row at line {line_number}")
        question_id = str(row["id"]).strip()
        if not question_id:
            raise ValueError(f"empty question id at line {line_number}")
        if question_id in seen_ids:
            raise ValueError(f"duplicate question id: {question_id}")
        if not isinstance(row["acceptable_pmcids"], list) or not row["acceptable_pmcids"]:
            raise ValueError(f"acceptable_pmcids must be non-empty: {question_id}")
        if row["phrasing"] not in VALID_PHRASINGS:
            raise ValueError(f"invalid phrasing: {question_id}")
        if row["acceptance_mode"] not in VALID_ACCEPTANCE_MODES:
            raise ValueError(f"invalid acceptance_mode: {question_id}")
        seen_ids.add(question_id)
        questions.append(row)
    if not questions:
        raise ValueError("evaluation dataset is empty")
    return EvalDataset(path=path, questions=questions, sha256=sha256_file(path))


def _citation_value(citation: Any, name: str) -> Any:
    value = getattr(citation, name, None)
    if value is not None:
        return value
    if isinstance(citation, dict):
        return citation.get(name)
    return None


def _pmcid(citation: Any) -> str:
    metadata = _citation_value(citation, "metadata") or {}
    return str(metadata.get("pmcid") or "").strip()


def _candidate_scores(citations: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for citation in citations:
        pmcid = _pmcid(citation)
        if not pmcid or pmcid in seen:
            continue
        seen.add(pmcid)
        rows.append(
            {
                "pmcid": pmcid,
                "dense_score": _citation_value(citation, "score"),
                "rerank_score": _citation_value(citation, "rerank_score"),
            }
        )
    return rows


def _actual_pmcids(citations: list[Any]) -> list[str]:
    return [row["pmcid"] for row in _candidate_scores(citations)]


def _rank(pmcids: list[str], targets: list[str]) -> int | None:
    target_set = set(targets)
    for index, pmcid in enumerate(pmcids, start=1):
        if pmcid in target_set:
            return index
    return None


def _merge_diagnostic_scores(row: dict[str, Any], diagnostics: dict[str, Any]) -> None:
    dense = {
        str(candidate.get("pmcid")): candidate.get("score")
        for candidate in diagnostics.get("raw_dense_candidates", [])
        if candidate.get("pmcid")
    }
    reranked = {
        str(candidate.get("pmcid")): candidate.get("rerank_score")
        for candidate in diagnostics.get("post_rerank_candidates", [])
        if candidate.get("pmcid")
    }
    for candidate in row["candidate_scores"]:
        pmcid = candidate["pmcid"]
        if candidate["dense_score"] is None:
            candidate["dense_score"] = dense.get(pmcid)
        if candidate["rerank_score"] is None:
            candidate["rerank_score"] = reranked.get(pmcid)


async def run_batch(
    service: Any,
    questions: list[dict[str, Any]],
    *,
    user_id: int,
    team_value: str,
    role: str,
    collection: str,
    diagnostic_top_k: int = DEFAULT_DIAGNOSTIC_TOP_K,
    diagnostics_collector: Callable[..., Awaitable[dict[str, Any]]] | None = None,
    per_question_timeout: float = 180.0,
) -> dict[str, Any]:
    if diagnostic_top_k <= 0:
        raise ValueError("diagnostic_top_k must be positive")
    if diagnostics_collector is None:
        diagnostics_collector = load_v313_diagnostics_collector()

    total = len(questions)
    print(
        f"[aidd-hit-diagnosis] running {total} questions "
        f"(collection={collection}, timeout={per_question_timeout:.0f}s/question)",
        file=sys.stderr,
        flush=True,
    )

    rows: list[dict[str, Any]] = []
    for index, question in enumerate(questions, start=1):
        question_text = str(question["question"])
        qid = str(question.get("id"))
        started = time.monotonic()

        async def _diagnose(question=question, question_text=question_text) -> dict[str, Any]:
            # Retrieval-only path: build_query_plan runs retrieve + rerank + display gate
            # WITHOUT the answer-generation LLM call. Hit diagnosis needs displayed
            # citations, not a generated answer (answer/faithfulness is T2-2/T2-3).
            plan = await service.build_query_plan(
                question_text,
                user_id=user_id,
                team_value=team_value,
                role=role,
                collection=collection,
            )
            citations = list(getattr(plan, "citations", []) or [])
            actual_pmcids = _actual_pmcids(citations)
            expected = str(question["expected_pmcid"])
            acceptable = [str(item) for item in question["acceptable_pmcids"]]
            rewritten_queries = list(getattr(plan, "rewritten_queries", None) or [question_text])
            diagnostics = await diagnostics_collector(
                service,
                rewritten_queries,
                user_id=user_id,
                team_value=team_value,
                role=role,
                collection=collection,
                raw_top_k=diagnostic_top_k,
            )
            row = {
                **question,
                "actual_pmcids": actual_pmcids,
                "expected_hit": expected in actual_pmcids,
                "acceptable_hit": bool(set(actual_pmcids) & set(acceptable)),
                "expected_rank": _rank(actual_pmcids, [expected]),
                "acceptable_rank": _rank(actual_pmcids, acceptable),
                "candidate_scores": _candidate_scores(citations),
                "used_knowledge_base": bool(getattr(plan, "used_knowledge_base", False)),
                "fallback_reason": getattr(plan, "fallback_reason", None),
                "degraded": bool(getattr(plan, "fallback_reason", None))
                or not bool(getattr(plan, "used_knowledge_base", False)),
                "query_trace": {
                    "contextual_query": getattr(plan, "contextual_query", None),
                    "rewritten_queries": rewritten_queries,
                },
                "diagnostics": diagnostics,
            }
            row["acceptance_hit"] = row["acceptable_hit"]
            _merge_diagnostic_scores(row, diagnostics)
            return row

        try:
            row = await asyncio.wait_for(_diagnose(), timeout=per_question_timeout)
            elapsed = time.monotonic() - started
            print(
                f"[{index}/{total}] {qid} lang={question.get('lang')} "
                f"hit={'Y' if row['expected_hit'] else 'N'} "
                f"rank={row.get('expected_rank') or '-'} "
                f"fallback={row.get('fallback_reason') or '-'} t={elapsed:.1f}s",
                file=sys.stderr,
                flush=True,
            )
        except Exception as exc:
            elapsed = time.monotonic() - started
            row = {
                **question,
                "actual_pmcids": [],
                "expected_hit": False,
                "acceptable_hit": False,
                "acceptance_hit": False,
                "expected_rank": None,
                "acceptable_rank": None,
                "candidate_scores": [],
                "used_knowledge_base": False,
                "fallback_reason": None,
                "degraded": True,
                "query_trace": {"contextual_query": None, "rewritten_queries": [question_text]},
                "diagnostics": {},
                "error": f"{type(exc).__name__}: {exc}",
            }
            print(
                f"[{index}/{total}] {qid} ERROR {type(exc).__name__} t={elapsed:.1f}s",
                file=sys.stderr,
                flush=True,
            )
        rows.append(row)
    sentinel_rows = [row for row in rows if row.get("sentinel") and not row.get("known_gap")]
    sentinel_hits = sum(bool(row["expected_hit"]) for row in sentinel_rows)
    return {
        "questions": rows,
        "summary": {
            "sentinel": {
                "count": len(sentinel_rows),
                "expected_hits": sentinel_hits,
                "expected_hit_rate": sentinel_hits / len(sentinel_rows) if sentinel_rows else 0.0,
            }
        },
    }


def _subset_summary(rows: list[dict[str, Any]], predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    subset = [row for row in rows if predicate(row)]
    hits = sum(bool(row["expected_hit"]) for row in subset)
    return {"count": len(subset), "expected_hits": hits, "expected_hit_rate": hits / len(subset) if subset else 0.0}


def _acceptance_summary(rows: list[dict[str, Any]], predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    subset = [row for row in rows if predicate(row)]
    hits = sum(bool(row["acceptance_hit"]) for row in subset)
    return {"count": len(subset), "acceptance_hits": hits, "acceptance_hit_rate": hits / len(subset) if subset else 0.0}


def _matches_phrasing(row: dict[str, Any], phrasing: str) -> bool:
    return row.get("phrasing") == phrasing


def _matches_broad_language(row: dict[str, Any], language: str) -> bool:
    return row.get("phrasing") == "broad" and row.get("lang") == language


def build_report(
    questions: list[dict[str, Any]],
    rows_by_id: dict[str, dict[str, Any]],
    *,
    dataset_sha256: str,
    kb_snapshot_id: str,
    collection: str,
) -> dict[str, Any]:
    rows = [
        {
            **question,
            **rows_by_id[str(question["id"])],
        }
        for question in questions
    ]
    for row in rows:
        if "acceptance_hit" not in row:
            row["acceptance_hit"] = bool(row["acceptable_hit"])
    sentinel = _subset_summary(rows, lambda row: bool(row.get("sentinel")) and not bool(row.get("known_gap")))
    known_gap = _subset_summary(rows, lambda row: bool(row.get("known_gap")))
    cross_lingual = _subset_summary(rows, lambda row: row.get("lang") == "cross_lingual")
    expected_hits = sum(bool(row["expected_hit"]) for row in rows)
    acceptable_hits = sum(bool(row["acceptable_hit"]) for row in rows)
    acceptance_hits = sum(bool(row["acceptance_hit"]) for row in rows)
    return {
        "complete": bool(rows) and all("error" not in row for row in rows),
        "metadata": {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "dataset": "",
            "dataset_sha256": dataset_sha256,
            "kb_snapshot_id": kb_snapshot_id,
            "collection": collection,
            "question_ids": [str(row["id"]) for row in rows],
        },
        "summary": {
            "count": len(rows),
            "expected_hits": expected_hits,
            "expected_hit_rate": expected_hits / len(rows) if rows else 0.0,
            "acceptable_hits": acceptable_hits,
            "acceptable_hit_rate": acceptable_hits / len(rows) if rows else 0.0,
            "acceptance_hits": acceptance_hits,
            "acceptance_hit_rate": acceptance_hits / len(rows) if rows else 0.0,
            "phrasing": {
                phrasing: _acceptance_summary(rows, lambda row: _matches_phrasing(row, phrasing))
                for phrasing in sorted(VALID_PHRASINGS)
            },
            "broad_language": {
                language: _acceptance_summary(
                    rows,
                    lambda row: _matches_broad_language(row, language),
                )
                for language in ("zh", "en")
            },
            "sentinel": sentinel,
            "sentinel_complete": sentinel["count"] > 0 and sentinel["expected_hits"] == sentinel["count"],
            "known_gap": known_gap,
            "cross_lingual": cross_lingual,
            "degraded_count": sum(bool(row.get("degraded")) for row in rows),
            "error_count": sum("error" in row for row in rows),
        },
        "questions": rows,
    }


def _format_rate(value: float) -> str:
    return f"{value:.1%}"


def write_reports(report: dict[str, Any], json_path: Path) -> Path:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = report["summary"]
    lines = [
        "# AIDD hit diagnosis",
        "",
        f"- Dataset SHA-256: `{report['metadata']['dataset_sha256']}`",
        f"- KB snapshot: `{report['metadata']['kb_snapshot_id']}`",
        f"- Collection: `{report['metadata']['collection']}`",
        f"- Expected hit rate: {_format_rate(summary['expected_hit_rate'])} ({summary['expected_hits']}/{summary['count']})",
        f"- Acceptable hit rate: {_format_rate(summary['acceptable_hit_rate'])} ({summary['acceptable_hits']}/{summary['count']})",
        f"- Acceptance hit rate: {_format_rate(summary['acceptance_hit_rate'])} ({summary['acceptance_hits']}/{summary['count']})",
        f"- Specific acceptance: {_format_rate(summary['phrasing']['specific']['acceptance_hit_rate'])} ({summary['phrasing']['specific']['acceptance_hits']}/{summary['phrasing']['specific']['count']})",
        f"- Broad acceptance: {_format_rate(summary['phrasing']['broad']['acceptance_hit_rate'])} ({summary['phrasing']['broad']['acceptance_hits']}/{summary['phrasing']['broad']['count']})",
        f"- Broad (zh) acceptance: {_format_rate(summary['broad_language']['zh']['acceptance_hit_rate'])} ({summary['broad_language']['zh']['acceptance_hits']}/{summary['broad_language']['zh']['count']})",
        f"- Broad (en) acceptance: {_format_rate(summary['broad_language']['en']['acceptance_hit_rate'])} ({summary['broad_language']['en']['acceptance_hits']}/{summary['broad_language']['en']['count']})",
        f"- Sentinel: {_format_rate(summary['sentinel']['expected_hit_rate'])} ({summary['sentinel']['expected_hits']}/{summary['sentinel']['count']}); {'PASS' if summary['sentinel_complete'] else '未闭环'}",
        f"- Cross-lingual: {_format_rate(summary['cross_lingual']['expected_hit_rate'])} ({summary['cross_lingual']['expected_hits']}/{summary['cross_lingual']['count']})",
        f"- Known gap rows: {summary['known_gap']['count']} (not blocking)",
        "",
        "| ID | Phrasing | Mode | Expected | Acceptable | Acceptance | Rank | PMCID top-k | Fallback | Degraded |",
        "|---|---|---|---:|---:|---:|---:|---|---|---|",
    ]
    for row in report["questions"]:
        lines.append(
            f"| {row['id']} | {row['phrasing']} | {row['acceptance_mode']} | {'Y' if row['expected_hit'] else 'N'} | {'Y' if row['acceptable_hit'] else 'N'} | {'Y' if row['acceptance_hit'] else 'N'} | {row.get('expected_rank') or '-'} | {', '.join(row.get('actual_pmcids', [])) or '-'} | {row.get('fallback_reason') or '-'} | {'Y' if row.get('degraded') else 'N'} |"
        )
    md_path = json_path.with_suffix(".md")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path


def _snapshot_id(path: Path) -> str:
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("snapshot_id")
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read KB snapshot: {path}") from exc
    if not str(value or "").strip():
        raise ValueError(f"KB snapshot_id is missing: {path}")
    return str(value)


def _identity_for_user_id(user_id: int | None) -> EvaluationIdentity:
    identity = load_evaluation_identity()
    if user_id is not None and identity.user_id != user_id:
        raise ValueError("--user-id must match EVALUATION_USER_ID")
    return identity


def _failed_question_row(question: dict[str, Any], error: str) -> dict[str, Any]:
    question_text = str(question["question"])
    return {
        **question,
        "actual_pmcids": [],
        "expected_hit": False,
        "acceptable_hit": False,
        "acceptance_hit": False,
        "expected_rank": None,
        "acceptable_rank": None,
        "candidate_scores": [],
        "used_knowledge_base": False,
        "fallback_reason": None,
        "degraded": True,
        "query_trace": {"contextual_query": None, "rewritten_queries": [question_text]},
        "diagnostics": {},
        "error": error,
    }


def _row_from_probe(question: dict[str, Any], probe: dict[str, Any], *, diagnostics: dict[str, Any]) -> dict[str, Any]:
    candidates = probe["citations"]
    actual_pmcids = [candidate["pmcid"] for candidate in candidates if candidate["displayed"]]
    expected = str(question["expected_pmcid"])
    acceptable = [str(item) for item in question["acceptable_pmcids"]]
    return {
        **question,
        "actual_pmcids": actual_pmcids,
        "expected_hit": expected in actual_pmcids,
        "acceptable_hit": bool(set(actual_pmcids) & set(acceptable)),
        "acceptance_hit": bool(set(actual_pmcids) & set(acceptable)),
        "expected_rank": _rank(actual_pmcids, [expected]),
        "acceptable_rank": _rank(actual_pmcids, acceptable),
        "candidate_scores": [
            {"pmcid": candidate["pmcid"], "dense_score": candidate.get("dense_score"), "rerank_score": candidate.get("rerank_score")}
            for candidate in candidates
        ],
        "used_knowledge_base": bool(probe.get("used_knowledge_base", actual_pmcids)),
        "fallback_reason": probe.get("fallback_reason"),
        "degraded": not bool(probe.get("used_knowledge_base", actual_pmcids)),
        "query_trace": {
            "contextual_query": probe.get("contextual_query", question["question"]),
            "rewritten_queries": probe.get("rewritten_queries", [question["question"]]),
        },
        "diagnostics": {**diagnostics, "plan_ms": probe.get("plan_ms")},
    }


def load_plan_batch(dataset: EvalDataset, plans_dir: Path) -> dict[str, Any]:
    """Aggregate externally completed single-question plan outputs."""
    rows: list[dict[str, Any]] = []
    for question in dataset.questions:
        plan_path = plans_dir / f"{question['id']}.json"
        try:
            probe = json.loads(plan_path.read_text(encoding="utf-8"))
            rows.append(_row_from_probe(question, probe, diagnostics={"external_plan": True}))
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
            rows.append(_failed_question_row(question, f"cannot load plan {plan_path}: {type(exc).__name__}: {exc}"))
    return {"questions": rows}


def run_isolated_batch(
    args: argparse.Namespace,
    dataset: EvalDataset,
    identity: EvaluationIdentity,
    kb_snapshot_id: str,
) -> dict[str, Any]:
    """Run each retrieval diagnosis in a fresh process to isolate gRPC from tokenizer forks."""
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="aidd-hit-diagnosis-") as temporary_dir:
        temporary_root = Path(temporary_dir)
        for index, question in enumerate(dataset.questions, start=1):
            question_id = str(question["id"])
            report_path = temporary_root / f"{index:02d}-{question_id}.json"
            command = [
                sys.executable,
                "-m",
                "app.ai.rag.scripts.aidd_hit_probe",
                "--question",
                str(question["question"]),
                "--collection",
                args.collection,
                "--user-id",
                str(identity.user_id),
                "--team-value",
                identity.team_value,
                "--role",
                identity.role,
                "--plan-output",
                str(report_path),
            ]
            try:
                completed = subprocess.run(
                    command,
                    cwd=SERVICE_ROOT,
                    text=True,
                    capture_output=True,
                    timeout=args.per_question_timeout + 30,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                row = _failed_question_row(question, f"subprocess timeout after {args.per_question_timeout:.0f}s")
            else:
                try:
                    probe = json.loads(report_path.read_text(encoding="utf-8"))
                    row = _row_from_probe(question, probe, diagnostics={"isolated_probe": True})
                    if completed.returncode:
                        row["error"] = f"child exited {completed.returncode}: {completed.stderr.strip()[-500:]}"
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    detail = completed.stderr.strip()[-500:] or completed.stdout.strip()[-500:]
                    row = _failed_question_row(
                        question,
                        f"child exited {completed.returncode}; {type(exc).__name__}: {exc}; {detail}",
                    )
            rows.append(row)
            print(
                f"[isolated {index}/{len(dataset.questions)}] {question_id} "
                f"hit={'Y' if row['expected_hit'] else 'N'} "
                f"error={row.get('error') or '-'}",
                file=sys.stderr,
                flush=True,
            )
    return {"questions": rows}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--collection", required=True)
    parser.add_argument("--user-id", type=int)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--plans-dir", type=Path, help="聚合外部完成的逐题 --plan-output 目录")
    parser.add_argument("--kb-snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--kb-snapshot-id")
    parser.add_argument("--diagnostic-top-k", type=int, default=DEFAULT_DIAGNOSTIC_TOP_K)
    parser.add_argument("--per-question-timeout", type=float, default=180.0)
    parser.add_argument(
        "--isolate-questions",
        action="store_true",
        help="逐题以干净子进程诊断，规避 gRPC channel 与 tokenizer fork 冲突",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dataset = load_dataset(args.dataset)
    identity = _identity_for_user_id(args.user_id)
    kb_snapshot_id = args.kb_snapshot_id or _snapshot_id(args.kb_snapshot)
    if args.plans_dir:
        batch = load_plan_batch(dataset, args.plans_dir)
    elif args.isolate_questions:
        batch = run_isolated_batch(args, dataset, identity, kb_snapshot_id)
    else:
        from app.ai.rag.rag_service import rag_service

        batch = asyncio.run(
            run_batch(
                rag_service,
                dataset.questions,
                user_id=identity.user_id,
                team_value=identity.team_value,
                role=identity.role,
                collection=args.collection,
                diagnostic_top_k=args.diagnostic_top_k,
                per_question_timeout=args.per_question_timeout,
            )
        )
    report = build_report(
        dataset.questions,
        {str(row["id"]): row for row in batch["questions"]},
        dataset_sha256=dataset.sha256,
        kb_snapshot_id=kb_snapshot_id,
        collection=args.collection,
    )
    report["metadata"]["dataset"] = str(args.dataset)
    write_reports(report, args.report)
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
