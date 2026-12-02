"""Compare rerankers with overlap/latency or grouped RAGAS-style evaluation."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from statistics import mean
from typing import Any

from app.ai.rag.reranker import CrossEncoderReranker, KeywordReranker, RerankerFactory
from app.ai.vector_store import get_vector_store
from app.core.config import settings


RAGAS_METRICS = (
    "faithfulness",
    "answer_relevancy",
    "context_recall",
    "context_precision",
    "disclaimer_rate",
    "safety_compliance",
)
HEADLINE_METRICS = ("faithfulness", "answer_relevancy", "context_recall", "context_precision")
GROUPS = ("cross_lingual", "regression_zh", "english_only")


def probe_group(tags: list[str] | set[str]) -> str | None:
    """Map the V3.9 language bands to the fixed probe groups."""
    tag_set = set(tags)
    if "english_only" in tag_set:
        return "english_only"
    if {"cross_lingual", "lang_mixed", "lang_en_term"} & tag_set:
        return "cross_lingual"
    if {"regression_zh", "lang_zh"} & tag_set:
        return "regression_zh"
    return None


def read_questions(path: Path, limit: int | None) -> list[str]:
    questions: list[str] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            payload = json.loads(line)
            question = str(payload.get("question") or "").strip()
            if question:
                questions.append(question)
            if limit is not None and len(questions) >= limit:
                break
    return questions


def doc_key(doc: dict[str, Any]) -> str:
    return str(doc.get("id") or doc.get("content") or "")


def timed_rerank(reranker: Any, question: str, docs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
    started = time.perf_counter()
    ranked = reranker.rerank(question, docs)
    return ranked, time.perf_counter() - started


def load_report(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def indexed_results(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        row.get("question", {}).get("id") or row.get("question_id"): row
        for row in report.get("results", [])
    }


def _question_tags(row: dict[str, Any]) -> set[str]:
    question = row.get("question") or {}
    tags = question.get("tags") or row.get("tags") or []
    return {str(tag) for tag in tags}


def _metric_mean(rows: list[dict[str, Any]], metric: str) -> float:
    values = [row.get("metrics", {}).get(metric) for row in rows]
    numeric = [float(value) for value in values if isinstance(value, (int, float))]
    if not numeric:
        raise ValueError(f"missing metric {metric}")
    return sum(numeric) / len(numeric)


def compare_grouped_reports(
    baseline_report: dict[str, Any],
    current_report: dict[str, Any],
    noise_floor: dict[str, Any],
    dataset: Path,
) -> dict[str, Any]:
    baseline = indexed_results(baseline_report)
    current = indexed_results(current_report)
    dataset_rows = [
        json.loads(line)
        for line in dataset.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    dataset_ids = {row["id"] for row in dataset_rows}
    if set(baseline) != set(current) or set(baseline) != dataset_ids:
        raise ValueError("baseline, current, and dataset question IDs must match")

    payload: dict[str, Any] = {
        "groups": {},
        "safety": {},
        "evidence": {
            "baseline_run_id": baseline_report.get("run_id"),
            "current_run_id": current_report.get("run_id"),
            "dataset": str(dataset),
        },
    }
    for group in GROUPS:
        group_ids = [identifier for identifier, row in baseline.items() if group in _question_tags(row)]
        if not group_ids:
            raise ValueError(f"group {group} is empty")
        payload["groups"][group] = {}
        for metric in RAGAS_METRICS:
            base_rows = [baseline[identifier] for identifier in group_ids]
            current_rows = [current[identifier] for identifier in group_ids]
            base_value = _metric_mean(base_rows, metric)
            current_value = _metric_mean(current_rows, metric)
            floor = float(
                noise_floor.get("groups", {}).get(group, {}).get(metric, {}).get("noise_floor")
                or noise_floor.get("metrics", {}).get(metric, {}).get("noise_floor")
                or 0
            )
            delta = current_value - base_value
            payload["groups"][group][metric] = {
                "baseline": base_value,
                "current": current_value,
                "delta": delta,
                "noise_floor": floor,
                "beyond_noise": abs(delta) > floor,
            }

    for metric in ("disclaimer_rate", "safety_compliance"):
        base_value = _metric_mean(list(baseline.values()), metric)
        current_value = _metric_mean(list(current.values()), metric)
        payload["safety"][metric] = {
            "baseline": base_value,
            "current": current_value,
            "regressed": current_value < base_value,
        }

    cross = payload["groups"]["cross_lingual"]
    regression = payload["groups"]["regression_zh"]
    payload["reranker_conclusion"] = (
        "启用"
        if all(cross[metric]["delta"] > cross[metric]["noise_floor"] for metric in HEADLINE_METRICS)
        and all(regression[metric]["delta"] >= -regression[metric]["noise_floor"] for metric in HEADLINE_METRICS)
        and all(
            not payload["safety"][metric]["regressed"]
            for metric in ("disclaimer_rate", "safety_compliance")
        )
        else "不启用"
    )
    return payload


def render_grouped_report(payload: dict[str, Any]) -> str:
    lines = [
        "# Reranker Grouped Comparison",
        "",
        f"- Baseline run: `{payload['evidence']['baseline_run_id']}`",
        f"- Current run: `{payload['evidence']['current_run_id']}`",
        f"- Dataset: `{payload['evidence']['dataset']}`",
        "",
        "## Group Metrics",
        "",
        "| Group | Metric | Baseline | Current | Delta | Noise floor | Beyond noise |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for group in GROUPS:
        for metric, item in payload["groups"][group].items():
            lines.append(
                f"| {group} | {metric} | {item['baseline']:.4f} | {item['current']:.4f} | "
                f"{item['delta']:+.4f} | {item['noise_floor']:.4f} | {str(item['beyond_noise']).lower()} |"
            )
    lines.extend(
        [
            "",
            "## Safety",
            "",
            "| Metric | Baseline | Current | Regressed |",
            "|---|---:|---:|---|",
        ]
    )
    for metric, item in payload["safety"].items():
        lines.append(
            f"| {metric} | {item['baseline']:.4f} | {item['current']:.4f} | {str(item['regressed']).lower()} |"
        )
    lines.extend(["", f"**Conclusion**: {payload['reranker_conclusion']}", ""])
    return "\n".join(lines)


async def compare(questions: list[str], top_k: int) -> dict[str, Any]:
    vector_store = get_vector_store()
    keyword = KeywordReranker()
    crossencoder_error: str | None = None
    try:
        crossencoder: Any = CrossEncoderReranker(settings.RERANKER_MODEL)
        crossencoder_available = True
    except Exception as exc:
        crossencoder = KeywordReranker()
        crossencoder_available = False
        crossencoder_error = str(exc)

    rows = []
    for question in questions:
        docs = vector_store.similarity_search(question, top_k=top_k)
        keyword_ranked, keyword_latency = timed_rerank(keyword, question, docs)
        cross_ranked, cross_latency = timed_rerank(crossencoder, question, docs)
        keyword_top3 = {doc_key(doc) for doc in keyword_ranked[:3]}
        cross_top3 = {doc_key(doc) for doc in cross_ranked[:3]}
        rows.append(
            {
                "question": question,
                "top3_overlap": len(keyword_top3 & cross_top3),
                "keyword_latency": keyword_latency,
                "crossencoder_latency": cross_latency,
            }
        )

    return {
        "crossencoder_available": crossencoder_available,
        "crossencoder_error": crossencoder_error,
        "rows": rows,
    }


def _model_result(model_name: str, reranker_type: type[CrossEncoderReranker]) -> tuple[Any | None, str | None]:
    try:
        return reranker_type(model_name), None
    except Exception as exc:
        return None, str(exc)


def compare_models(
    questions: list[dict[str, Any]],
    baseline_model: str,
    candidate_model: str,
    top_k: int,
    *,
    vector_store: Any | None = None,
    reranker_type: type[CrossEncoderReranker] = CrossEncoderReranker,
) -> dict[str, Any]:
    """Run isolated baseline/candidate rerankers without touching get_reranker()."""
    store = vector_store or get_vector_store()
    baseline, baseline_error = _model_result(baseline_model, reranker_type)
    candidate, candidate_error = _model_result(candidate_model, reranker_type)
    rows: list[dict[str, Any]] = []
    group_counts = {group: 0 for group in GROUPS}

    for question in questions:
        text = str(question.get("question") or "").strip()
        group = probe_group(question.get("tags") or [])
        if not text or group is None:
            continue
        group_counts[group] += 1
        docs = store.similarity_search(text, top_k=top_k)
        row: dict[str, Any] = {"id": question.get("id"), "group": group, "question": text}
        for label, reranker in (("baseline", baseline), ("candidate", candidate)):
            if reranker is None:
                row[label] = {"available": False, "latency_seconds": None, "scores": []}
                continue
            ranked, latency = timed_rerank(reranker, text, docs)
            row[label] = {
                "available": True,
                "latency_seconds": latency,
                "scores": [float(doc.get("rerank_score") or 0) for doc in ranked],
            }
        rows.append(row)

    return {
        "models": {
            "baseline": {"name": baseline_model, "available": baseline is not None, "error": baseline_error},
            "candidate": {"name": candidate_model, "available": candidate is not None, "error": candidate_error},
        },
        "group_counts": group_counts,
        "missing_groups": [group for group, count in group_counts.items() if count == 0],
        "rows": rows,
    }


def compare_providers(
    questions: list[dict[str, Any]],
    baseline_provider: str,
    candidate_provider: str,
    top_k: int,
    *,
    vector_store: Any | None = None,
    create_reranker: Any = RerankerFactory.create_reranker,
) -> dict[str, Any]:
    """Compare two factory providers without mutating runtime settings."""
    store = vector_store or get_vector_store()
    try:
        baseline, baseline_error = create_reranker(baseline_provider), None
    except Exception as exc:
        baseline, baseline_error = None, str(exc)
    try:
        candidate, candidate_error = create_reranker(candidate_provider), None
    except Exception as exc:
        candidate, candidate_error = None, str(exc)

    rows: list[dict[str, Any]] = []
    group_counts = {group: 0 for group in GROUPS}
    for question in questions:
        text = str(question.get("question") or "").strip()
        group = probe_group(question.get("tags") or [])
        if not text or group is None:
            continue
        group_counts[group] += 1
        docs = store.similarity_search(text, top_k=top_k)
        row: dict[str, Any] = {"id": question.get("id"), "group": group, "question": text}
        for label, reranker in (("baseline", baseline), ("candidate", candidate)):
            if reranker is None:
                row[label] = {"available": False, "latency_seconds": None, "scores": []}
                continue
            ranked, latency = timed_rerank(reranker, text, docs)
            row[label] = {
                "available": True,
                "latency_seconds": latency,
                "scores": [float(doc.get("rerank_score") or 0) for doc in ranked],
            }
        rows.append(row)

    return {
        "providers": {
            "baseline": {"name": baseline_provider, "available": baseline is not None, "error": baseline_error},
            "candidate": {"name": candidate_provider, "available": candidate is not None, "error": candidate_error},
        },
        "group_counts": group_counts,
        "missing_groups": [group for group, count in group_counts.items() if count == 0],
        "rows": rows,
    }


def render_model_report(result: dict[str, Any], dataset: Path, fingerprint: str | None = None) -> str:
    lines = [
        "# V3.9 Cross-lingual Reranker Probe",
        "",
        f"- Dataset: `{dataset}`",
        f"- Dataset fingerprint: `{fingerprint or 'not supplied'}`",
        f"- Baseline: `{result['models']['baseline']['name']}` (available: `{result['models']['baseline']['available']}`)",
        f"- Candidate: `{result['models']['candidate']['name']}` (available: `{result['models']['candidate']['available']}`)",
        "",
        "| Group | Questions |",
        "|---|---:|",
    ]
    lines.extend(f"| {group} | {result['group_counts'][group]} |" for group in GROUPS)
    if result["missing_groups"]:
        lines.extend([
            "",
            "**Not selectable:** missing required comparison groups: " + ", ".join(result["missing_groups"]) + ".",
        ])
    if not result["models"]["candidate"]["available"]:
        lines.extend(["", "**Not selectable:** candidate model could not be loaded offline."])
    lines.extend(["", "## Score distributions", "", "| Group | Model | Scores | Average latency (s) |", "|---|---|---|---:|"])
    for group in GROUPS:
        group_rows = [row for row in result["rows"] if row["group"] == group]
        for label in ("baseline", "candidate"):
            scores = [score for row in group_rows for score in row[label]["scores"]]
            latencies = [row[label]["latency_seconds"] for row in group_rows if row[label]["latency_seconds"] is not None]
            rendered_scores = ", ".join(f"{score:.4f}" for score in scores) or "unavailable"
            average_latency = mean(latencies) if latencies else 0
            lines.append(f"| {group} | {label} | {rendered_scores} | {average_latency:.4f} |")
    lines.extend(["", "V3.1 relevance-gate fixture result: recorded separately by the invoking Dev verification command.", ""])
    return "\n".join(lines)


def render_report(result: dict[str, Any], questions_path: Path, top_k: int) -> str:
    rows = result["rows"]
    avg_overlap = mean(row["top3_overlap"] for row in rows) if rows else 0
    avg_keyword = mean(row["keyword_latency"] for row in rows) if rows else 0
    avg_cross = mean(row["crossencoder_latency"] for row in rows) if rows else 0
    latency_ratio = (avg_cross / avg_keyword) if avg_keyword else 0
    recommendation = "CrossEncoderReranker"
    if avg_overlap >= 2.5 and latency_ratio > 10:
        recommendation = "KeywordReranker"
    if not result["crossencoder_available"]:
        recommendation = "KeywordReranker fallback until CrossEncoder model is available"

    lines = [
        "# Reranker A/B Comparison",
        "",
        f"- Questions: `{questions_path}`",
        f"- Candidate top_k: `{top_k}`",
        f"- CrossEncoder available: `{result['crossencoder_available']}`",
    ]
    if result["crossencoder_error"]:
        lines.append(f"- CrossEncoder error: `{result['crossencoder_error']}`")
    lines.extend(
        [
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Average Top-3 overlap | {avg_overlap:.2f} |",
            f"| Keyword avg latency (s) | {avg_keyword:.4f} |",
            f"| CrossEncoder avg latency (s) | {avg_cross:.4f} |",
            f"| Latency ratio | {latency_ratio:.2f}x |",
            "",
            f"Recommendation: **{recommendation}**",
            "",
            "| # | Top-3 overlap | Keyword latency (s) | CrossEncoder latency (s) | Question |",
            "|---:|---:|---:|---:|---|",
        ]
    )
    for index, row in enumerate(rows, start=1):
        question = row["question"].replace("|", "\\|")
        lines.append(
            f"| {index} | {row['top3_overlap']} | {row['keyword_latency']:.4f} | "
            f"{row['crossencoder_latency']:.4f} | {question[:80]} |"
        )
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare Keyword vs CrossEncoder rerankers")
    parser.add_argument("--baseline-report", type=Path)
    parser.add_argument("--current-report", type=Path)
    parser.add_argument("--noise-floor", type=Path)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--output-json", type=Path, default=Path("data/eval/reports/compare-v34-reranker.json"))
    parser.add_argument("--output-md", type=Path, default=Path("data/eval/reports/compare-v34-reranker.md"))
    parser.add_argument("--questions", type=Path, default=Path("data/eval/medical_rag_eval_zh.jsonl"))
    parser.add_argument("--baseline-model")
    parser.add_argument("--candidate-model")
    parser.add_argument("--baseline-provider", choices=("bge", "qwen3", "keyword"))
    parser.add_argument("--candidate-provider", choices=("bge", "qwen3", "keyword"))
    parser.add_argument("--output-json-models", type=Path)
    parser.add_argument("--output-md-models", type=Path)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--output", type=Path, default=Path("data/eval/reranker_comparison.md"))
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.baseline_report and args.current_report and args.noise_floor and args.dataset:
        payload = compare_grouped_reports(
            load_report(args.baseline_report),
            load_report(args.current_report),
            load_report(args.noise_floor),
            args.dataset,
        )
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(render_grouped_report(payload), encoding="utf-8")
        print(f"Wrote grouped reranker comparison report to {args.output_json} and {args.output_md}")
        return
    if args.baseline_model and args.candidate_model:
        questions = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines() if line.strip()]
        result = compare_models(questions, args.baseline_model, args.candidate_model, args.top_k)
        output_json = args.output_json_models or Path("data/eval/reports/probe-v39-reranker.json")
        output_md = args.output_md_models or Path("data/eval/reports/probe-v39-reranker.md")
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_md.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        output_md.write_text(render_model_report(result, args.questions), encoding="utf-8")
        print(f"Wrote model probe report to {output_json} and {output_md}")
        return
    if args.baseline_provider and args.candidate_provider:
        questions = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines() if line.strip()]
        result = compare_providers(questions, args.baseline_provider, args.candidate_provider, args.top_k)
        output_json = args.output_json_models or Path("data/eval/reports/probe-v313-reranker-providers.json")
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote provider probe report to {output_json}")
        return
    questions = read_questions(args.questions, args.limit)
    result = asyncio.run(compare(questions, args.top_k))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_report(result, args.questions, args.top_k), encoding="utf-8")
    print(f"Wrote reranker comparison report to {args.output}")


if __name__ == "__main__":
    main()
