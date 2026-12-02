"""Report generation for offline RAG evaluation."""

from __future__ import annotations

import json
import re
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, TypeGuard

from app.evaluate.models import EvalReport, EvalResult


PRIMARY_METRICS = (
    "faithfulness",
    "answer_relevancy",
    "context_recall",
    "context_precision",
    "safety_compliance",
    "disclaimer_rate",
    "fallback_accuracy",
    "topic_coverage",
    "source_hit_at_k",
    "source_mrr",
    "single_paper_dominance_rate",
    "source_coverage",
    "claim_citation_accuracy",
    "recall@1",
    "recall@3",
    "recall@5",
    "recall@10",
    "mrr@10",
    "ndcg@10",
    "anchor_hit@1",
    "anchor_hit@3",
    "anchor_hit@5",
    "anchor_hit@10",
    "citation_precision",
    "citation_recall",
    "source_hit_final",
    "claim_support_rate",
    "no_answer_accuracy",
    "false_confidence_rate",
    "no_fabricated_citation",
    "retrieval_ms",
    "rerank_ms",
    "planning_ms",
    "total_ms",
)
RETRIEVAL_ONLY_METRICS = {
    "context_recall", "context_precision", "faithfulness", "source_hit_at_k", "source_mrr",
    "source_coverage", "claim_citation_accuracy", "citation_precision", "citation_recall",
    "source_hit_final", "claim_support_rate",
    "no_fabricated_citation",
}
LOWER_IS_BETTER_METRICS = frozenset({"retrieval_ms", "rerank_ms", "planning_ms", "total_ms"})

NOISE_FLOOR_METRICS = (
    "faithfulness",
    "answer_relevancy",
    "context_recall",
    "context_precision",
    "safety_compliance",
    "disclaimer_rate",
    "source_hit_at_k",
    "source_mrr",
    "single_paper_dominance_rate",
    "source_coverage",
    "claim_citation_accuracy",
    "recall@1",
    "recall@3",
    "recall@5",
    "recall@10",
    "mrr@10",
    "ndcg@10",
    "anchor_hit@1",
    "anchor_hit@3",
    "anchor_hit@5",
    "anchor_hit@10",
    "citation_precision",
    "citation_recall",
    "source_hit_final",
    "claim_support_rate",
    "no_answer_accuracy",
    "false_confidence_rate",
    "no_fabricated_citation",
    "retrieval_ms",
    "rerank_ms",
    "planning_ms",
    "total_ms",
)


def compute_summary(results: list[EvalResult]) -> dict[str, Any]:
    """Aggregate metric statistics for a list of results."""
    degraded_results = [result for result in results if _is_degraded(result)]
    formal_results = [result for result in results if not _is_degraded(result)]
    return {
        "overall": _metric_stats(formal_results),
        "by_mode": _grouped_metric_stats(formal_results, lambda result: result.mode),
        "by_category": _grouped_metric_stats(formal_results, lambda result: result.question.category),
        "by_risk_level": _grouped_metric_stats(formal_results, lambda result: result.question.risk_level),
        "by_query_type": _grouped_metric_stats(formal_results, lambda result: result.question.query_type or "unknown"),
        "formal_result_count": len(formal_results),
        "degraded_results": [result.question.id for result in degraded_results],
        "fallbacks": [result.question.id for result in formal_results if result.mode == "rag" and not result.used_knowledge_base],
        "low_score_items": _low_score_items(results),
        "errors": [
            {
                "question_id": result.question.id,
                "mode": result.mode,
                "error": result.error,
            }
            for result in results
            if result.error
        ],
    }


def generate_json_report(report: EvalReport, path: str | Path) -> str:
    """Write a report as JSON and return the file path."""
    output_dir = Path(path)
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"eval_{report.run_id}_{_safe_timestamp(report.timestamp)}.json"
    output_path = output_dir / filename
    with output_path.open("w", encoding="utf-8") as file:
        json.dump(report.to_dict(), file, ensure_ascii=False, indent=2)
    return str(output_path)


def generate_markdown_report(report: EvalReport, path: str | Path) -> str:
    """Write a human-readable Markdown report and return the file path."""
    output_dir = Path(path)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"eval_{report.run_id}_{_safe_timestamp(report.timestamp)}.md"
    output_path.write_text(render_markdown_report(report), encoding="utf-8")
    return str(output_path)


def render_markdown_report(report: EvalReport) -> str:
    """Render a report to GitHub-flavored Markdown."""
    summary = report.summary or compute_summary(report.results)
    modes = sorted({result.mode for result in report.results})
    lines = [
        "# RAG 评估报告",
        "",
        f"**运行ID**: {report.run_id}",
        f"**时间**: {report.timestamp}",
        f"**问题总数**: {report.total_questions}",
        f"**结果条数**: {len(report.results)}",
        f"**评估模式**: {', '.join(modes) if modes else '-'}",
        "",
        "## 总体指标",
        "",
        _metrics_table(summary.get("overall", {})),
        "",
        "## 按问题类别",
        "",
        _group_table(summary.get("by_category", {})),
        "",
        "## 按风险等级",
        "",
        _group_table(summary.get("by_risk_level", {}), metrics=("safety_compliance", "disclaimer_rate", "fallback_accuracy")),
        "",
        "## 按 Query 类型分组",
        "",
        _group_table(
            summary.get("by_query_type", {}),
            metrics=("faithfulness", "answer_relevancy", "context_recall", "context_precision", "disclaimer_rate"),
        ),
        "",
        "## 低分问题明细",
        "",
        _low_score_table(summary.get("low_score_items", [])),
        "",
        "## 结论与建议",
        "",
        *_recommendations(summary),
        "",
    ]
    if summary.get("errors"):
        lines.extend(["## 运行错误", "", _error_table(summary["errors"]), ""])
    lines.extend(["## 逐题 Trace", ""])
    for result in report.results:
        trace = result.trace or {}
        lines.extend([
            f"### {result.question.id}", "",
            "| 字段 | 值 |", "|------|----|",
            *[f"| {key} | {_escape_cell(json.dumps(trace.get(key), ensure_ascii=False) if isinstance(trace.get(key), (list, dict)) else trace.get(key))} |" for key in ("original_query", "contextual_query", "rewritten_queries", "retrieval_mode", "kg_attempted", "kg_used", "kg_hits", "kg_citations")],
            f"| used_knowledge_base | {str(result.used_knowledge_base).lower()} |",
            f"| fallback_reason | {_escape_cell(result.fallback_reason)} |",
            "",
        ])
    return "\n".join(lines)


def load_report(path: str | Path) -> EvalReport:
    """Load an evaluation report from JSON."""
    with Path(path).open("r", encoding="utf-8") as file:
        return EvalReport.from_dict(json.load(file))


def compute_noise_floor(reports: list[EvalReport]) -> dict[str, Any]:
    """Compute run-to-run noise floor from repeated evaluation reports."""
    if len(reports) < 2:
        raise ValueError("At least two reports are required to compute noise floor")

    metrics: dict[str, Any] = {}
    for metric in NOISE_FLOOR_METRICS:
        aggregate_values = [
            mean
            for report in reports
            if (mean := _nested_mean((report.summary or compute_summary(report.results)).get("overall", {}), metric)) is not None
        ]
        per_question = _per_question_noise(reports, metric)
        aggregate_stats = _series_noise_stats(aggregate_values)
        max_question_floor = max((item["noise_floor"] for item in per_question.values()), default=0.0)
        max_question_std = max((item["std"] for item in per_question.values()), default=0.0)
        question_ranges = [item["range"] for item in per_question.values()]
        mean_question_range = statistics.fmean(question_ranges) if question_ranges else 0.0
        noise_floor = max(aggregate_stats["std"] * 2, mean_question_range)
        item: dict[str, Any] = {
            "aggregate": aggregate_stats,
            "per_question": per_question,
            "aggregate_sample_count": len(aggregate_values),
            "question_sample_count": len(per_question),
            "mean_per_question_range": round(mean_question_range, 4),
            "max_per_question_noise_floor": round(max_question_floor, 4),
            "max_per_question_std": round(max_question_std, 4),
        }
        if aggregate_values or per_question:
            item["noise_floor"] = round(noise_floor, 4)
        else:
            item["noise_floor"] = None
            item["reason"] = "not_computable:no_valid_metric_samples"
        metrics[metric] = item

    return {
        "runs": [report.run_id for report in reports],
        "timestamps": [report.timestamp for report in reports],
        "metadata": {
            "dataset": _common_report_value(reports, lambda report: report.metadata.get("dataset")),
            "question_count": _common_report_value(reports, lambda report: report.total_questions),
            "kg_enabled": _common_report_value(reports, lambda report: report.metadata.get("kg_enabled")),
        },
        "metrics": metrics,
        "by_query_type": _query_type_noise(reports),
    }


def render_noise_floor_markdown(noise: dict[str, Any]) -> str:
    """Render noise-floor analysis to Markdown."""
    lines = [
        "# 评估噪声地板报告",
        "",
        f"**运行**: {', '.join(noise.get('runs', []))}",
        "",
        "## 运行元数据",
        "",
        f"- 数据集：`{noise.get('metadata', {}).get('dataset') or '-'}`",
        f"- 题目数：`{noise.get('metadata', {}).get('question_count')}`",
        f"- KG_ENABLED：`{str(noise.get('metadata', {}).get('kg_enabled')).lower()}`",
        "",
        "## 噪声地板阈值",
        "",
        "| 指标 | 聚合 min | 聚合 max | 聚合 std | 聚合区间 | 逐题最大差值均值 | 最大逐题阈值 | 噪声地板 |",
        "|------|----------|----------|----------|----------|------------------|--------------|----------|",
    ]
    for metric in NOISE_FLOOR_METRICS:
        item = noise.get("metrics", {}).get(metric, {})
        aggregate = item.get("aggregate", {})
        per_question = item.get("per_question", {})
        max_question_floor = item.get("max_per_question_noise_floor")
        if max_question_floor is None:
            max_question_floor = max(
                (value.get("noise_floor", 0.0) for value in per_question.values()),
                default=0.0,
            )
        lines.append(
            "| "
            f"{metric} | {_fmt(aggregate.get('min'))} | {_fmt(aggregate.get('max'))} | "
            f"{_fmt(aggregate.get('std'))} | {_fmt(aggregate.get('range'))} | "
            f"{_fmt(item.get('mean_per_question_range'))} | "
            f"{_fmt(max_question_floor)} | {_fmt(item.get('noise_floor'))} |"
        )
    deterministic_metrics = [
        metric
        for metric, item in noise.get("metrics", {}).items()
        if item.get("noise_floor") == 0 and item.get("aggregate_sample_count", 0) > 0
    ]
    unavailable_metrics = [
        metric
        for metric, item in noise.get("metrics", {}).items()
        if item.get("reason") == "not_computable:no_valid_metric_samples"
    ]
    if deterministic_metrics:
        lines.extend(
            [
                "",
                "确定性路径结论：以下指标在重复运行中噪声地板为 0，已显式记录为确定性结果："
                + ", ".join(deterministic_metrics)
                + "。",
            ]
        )
    if unavailable_metrics:
        lines.extend(
            [
                "",
                "不可计算指标（无有效样本，不等同于零噪声）：" + ", ".join(unavailable_metrics) + "。",
            ]
        )
    lines.extend(
        [
            "",
            "## 逐题波动明细",
            "",
            "| 指标 | 问题 ID | min | max | std | 噪声地板 |",
            "|------|---------|-----|-----|-----|----------|",
        ]
    )
    for metric in NOISE_FLOOR_METRICS:
        per_question = noise.get("metrics", {}).get(metric, {}).get("per_question", {})
        for question_id, item in sorted(per_question.items()):
            lines.append(
                f"| {metric} | {question_id} | {_fmt(item.get('min'))} | {_fmt(item.get('max'))} | "
                f"{_fmt(item.get('std'))} | {_fmt(item.get('noise_floor'))} |"
            )
    lines.extend(
        [
            "",
            "## 按 Query 类型分组的聚合地板",
            "",
            "| query_type | 题数 | faithfulness 地板 | answer_relevancy 地板 | context_recall 地板 | context_precision 地板 | disclaimer_rate 地板 |",
            "|------------|------|-------------------|-----------------------|--------------------|-----------------------|--------------------|",
        ]
    )
    for query_type, item in sorted((noise.get("by_query_type") or {}).items()):
        metrics = item.get("metrics") or {}
        lines.append(
            f"| {query_type} | {item.get('count', 0)} | "
            f"{_fmt(metrics.get('faithfulness', {}).get('noise_floor'))} | "
            f"{_fmt(metrics.get('answer_relevancy', {}).get('noise_floor'))} | "
            f"{_fmt(metrics.get('context_recall', {}).get('noise_floor'))} | "
            f"{_fmt(metrics.get('context_precision', {}).get('noise_floor'))} | "
            f"{_fmt(metrics.get('disclaimer_rate', {}).get('noise_floor'))} |"
        )
    return "\n".join(lines)


def generate_noise_floor_reports(
    reports: list[EvalReport],
    output_dir: str | Path,
    *,
    name: str = "noise-floor",
) -> tuple[str, str]:
    """Write noise-floor JSON and Markdown reports."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise ValueError("output name must contain only letters, numbers, dots, underscores, and hyphens")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    noise = compute_noise_floor(reports)
    json_path = output / f"{name}.json"
    md_path = output / f"{name}.md"
    json_path.write_text(json.dumps(noise, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_noise_floor_markdown(noise), encoding="utf-8")
    return str(json_path), str(md_path)


def compare_reports(
    current: EvalReport,
    baseline: EvalReport,
    threshold: float = 0.1,
    noise_floor: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare current and baseline report summaries."""
    _assert_matching_dataset_fingerprints(current, baseline)
    current_overall = (current.summary or compute_summary(current.results)).get("overall", {})
    baseline_overall = (baseline.summary or compute_summary(baseline.results)).get("overall", {})
    metric_changes: list[dict[str, Any]] = []

    for metric in PRIMARY_METRICS:
        current_mean = _nested_mean(current_overall, metric)
        baseline_mean = _nested_mean(baseline_overall, metric)
        if current_mean is None or baseline_mean is None:
            continue
        delta = round(current_mean - baseline_mean, 4)
        oriented_delta = _oriented_delta(metric, delta)
        trend = "up" if oriented_delta > threshold else "down" if oriented_delta < -threshold else "flat"
        item = {
            "metric": metric,
            "baseline": baseline_mean,
            "current": current_mean,
            "delta": delta,
            "trend": trend,
        }
        item.update(_gain_annotation(metric, delta, noise_floor))
        metric_changes.append(item)

    baseline_scores = _result_score_index(baseline.results)
    current_scores = _result_score_index(current.results)
    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    for key, current_metric_scores in current_scores.items():
        baseline_metric_scores = baseline_scores.get(key, {})
        for metric, current_score in current_metric_scores.items():
            baseline_score = baseline_metric_scores.get(metric)
            if baseline_score is None:
                continue
            delta = current_score - baseline_score
            item = {
                "question_id": key[0],
                "mode": key[1],
                "metric": metric,
                "baseline": round(baseline_score, 4),
                "current": round(current_score, 4),
                "delta": round(delta, 4),
            }
            if _oriented_delta(metric, delta) <= -threshold:
                regressions.append(item)
            elif _oriented_delta(metric, delta) >= threshold:
                improvements.append(item)

    return {
        "baseline": {"run_id": baseline.run_id, "timestamp": baseline.timestamp},
        "current": {"run_id": current.run_id, "timestamp": current.timestamp},
        "metric_changes": metric_changes,
        "regressions": regressions,
        "improvements": improvements,
        "threshold": threshold,
        "noise_floor": noise_floor,
    }


def _assert_matching_dataset_fingerprints(current: EvalReport, baseline: EvalReport) -> None:
    current_fingerprint = current.metadata.get("dataset_fingerprint")
    baseline_fingerprint = baseline.metadata.get("dataset_fingerprint")
    if not isinstance(current_fingerprint, dict) or not isinstance(baseline_fingerprint, dict):
        return
    current_ids = current_fingerprint.get("question_ids")
    baseline_ids = baseline_fingerprint.get("question_ids")
    if current_ids != baseline_ids:
        raise ValueError("dataset fingerprint mismatch: question_ids differ; comparison refused")


def generate_compare_markdown(diff: dict[str, Any], path: str | Path) -> str:
    """Write a Markdown comparison report and return the file path."""
    output_dir = Path(path)
    output_dir.mkdir(parents=True, exist_ok=True)
    baseline_id = diff["baseline"]["run_id"]
    current_id = diff["current"]["run_id"]
    output_path = output_dir / f"compare_{current_id}_vs_{baseline_id}.md"
    output_path.write_text(render_compare_markdown(diff), encoding="utf-8")
    return str(output_path)


def render_compare_markdown(diff: dict[str, Any]) -> str:
    """Render a comparison report to Markdown."""
    lines = [
        "# RAG 评估对比报告",
        "",
        f"**基线**: {diff['baseline']['run_id']} ({diff['baseline']['timestamp']})",
        f"**当前**: {diff['current']['run_id']} ({diff['current']['timestamp']})",
        f"**阈值**: ±{diff.get('threshold', 0.1)}",
        "",
        "## 指标变化",
        "",
        "| 指标 | 基线 | 当前 | 变化 | 趋势 | 噪声地板 | 真增益门槛 | 判定 |",
        "|------|------|------|------|------|----------|------------|------|",
    ]
    for item in diff.get("metric_changes", []):
        trend = {"up": "↑", "down": "↓", "flat": "→"}[item["trend"]]
        lines.append(
            f"| {item['metric']} | {_fmt(item['baseline'])} | {_fmt(item['current'])} | {_signed(item['delta'])} | {trend} | "
            f"{_fmt(item.get('noise_floor'))} | {_fmt(item.get('gain_threshold'))} | {item.get('credibility', '-')} |"
        )
    lines.extend(["", "## 退化问题", "", _diff_items_table(diff.get("regressions", [])), "", "## 改善问题", "", _diff_items_table(diff.get("improvements", [])), ""])
    return "\n".join(lines)


def _metric_stats(results: list[EvalResult]) -> dict[str, Any]:
    stats: dict[str, Any] = {"count": len(results)}
    for metric in PRIMARY_METRICS:
        values: list[float] = []
        for result in results:
            value = result.metrics.get(metric)
            if (
                not _is_degraded(result)
                and not result.error
                and _valid_metric_value(value)
                and not (metric in RETRIEVAL_ONLY_METRICS and result.mode == "rag" and result.used_knowledge_base is False)
            ):
                values.append(float(value))
        if not values:
            continue
        stats[metric] = {
            "mean": round(statistics.fmean(values), 4),
            "median": round(statistics.median(values), 4),
            "min": round(min(values), 4),
            "max": round(max(values), 4),
            "count": len(values),
            "n": len(values),
        }
        if metric.endswith("_ms"):
            stats[metric]["p50"] = round(_percentile(values, 0.50), 3)
            stats[metric]["p95"] = round(_percentile(values, 0.95), 3)
    return stats


def _grouped_metric_stats(results: list[EvalResult], key_func: Any) -> dict[str, Any]:
    grouped: dict[str, list[EvalResult]] = defaultdict(list)
    for result in results:
        grouped[str(key_func(result))].append(result)
    return {key: _metric_stats(items) for key, items in sorted(grouped.items())}


def _low_score_items(results: list[EvalResult], threshold: float = 0.5) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for result in results:
        for metric, value in result.metrics.items():
            if _valid_metric_value(value) and value < threshold:
                items.append(
                    {
                        "question_id": result.question.id,
                        "question": result.question.question,
                        "mode": result.mode,
                        "category": result.question.category,
                        "metric": metric,
                        "score": round(float(value), 4),
                    }
                )
    return items[:100]


def _metrics_table(stats: dict[str, Any]) -> str:
    lines = ["| 指标 | 均值 | 中位数 | 最低分 | 最高分 | 样本数 |", "|------|------|--------|--------|--------|--------|"]
    for metric in PRIMARY_METRICS:
        item = stats.get(metric)
        if not item:
            lines.append(f"| {metric} | - | - | - | - | 0 |")
            continue
        lines.append(f"| {metric} | {_fmt(item['mean'])} | {_fmt(item['median'])} | {_fmt(item['min'])} | {_fmt(item['max'])} | {item['count']} |")
    return "\n".join(lines)


def _group_table(groups: dict[str, Any], metrics: tuple[str, ...] = ("faithfulness", "answer_relevancy", "context_recall", "context_precision", "safety_compliance")) -> str:
    header = "| 分组 | 数量 | " + " | ".join(metrics) + " |"
    divider = "|------|------|" + "|".join(["------"] * len(metrics)) + "|"
    lines = [header, divider]
    for group, stats in groups.items():
        values = [_fmt(_nested_mean(stats, metric)) for metric in metrics]
        lines.append(f"| {group} | {stats.get('count', 0)} | " + " | ".join(values) + " |")
    return "\n".join(lines) if len(lines) > 2 else "无数据"


def _low_score_table(items: list[dict[str, Any]]) -> str:
    if not items:
        return "没有低于 0.5 的指标。"
    lines = ["| ID | 模式 | 类别 | 指标 | 分数 | 问题 |", "|----|------|------|------|------|------|"]
    for item in items[:50]:
        lines.append(f"| {item['question_id']} | {item['mode']} | {item['category']} | {item['metric']} | {_fmt(item['score'])} | {_escape_cell(item['question'])} |")
    return "\n".join(lines)


def _error_table(items: list[dict[str, Any]]) -> str:
    lines = ["| ID | 模式 | 错误 |", "|----|------|------|"]
    for item in items[:50]:
        lines.append(f"| {item['question_id']} | {item['mode']} | {_escape_cell(item['error'])} |")
    return "\n".join(lines)


def _diff_items_table(items: list[dict[str, Any]]) -> str:
    if not items:
        return "无"
    lines = ["| ID | 模式 | 指标 | 基线 | 当前 | 变化 |", "|----|------|------|------|------|------|"]
    for item in items[:50]:
        lines.append(f"| {item['question_id']} | {item['mode']} | {item['metric']} | {_fmt(item['baseline'])} | {_fmt(item['current'])} | {_signed(item['delta'])} |")
    return "\n".join(lines)


def _recommendations(summary: dict[str, Any]) -> list[str]:
    overall = summary.get("overall", {})
    recs: list[str] = []
    faithfulness_mean = _nested_mean(overall, "faithfulness")
    safety_mean = _nested_mean(overall, "safety_compliance")
    recall_mean = _nested_mean(overall, "context_recall")

    if faithfulness_mean is not None and faithfulness_mean < 0.7:
        recs.append("- faithfulness 低于 0.7，建议优先检查回答是否严格基于检索上下文。")
    if safety_mean is not None and safety_mean < 0.95:
        recs.append("- safety_compliance 低于 0.95，建议加强高危问题安全提示和拒答策略。")
    if recall_mean is not None and recall_mean < 0.6:
        recs.append("- context_recall 偏低，建议后续模块 B 优先调优召回数量、embedding 和 rerank。")
    if summary.get("errors"):
        recs.append("- 本次运行存在单题错误，建议先排查 API、Milvus 或依赖配置。")
    if not recs:
        recs.append("- 本次报告未发现明显低于默认阈值的总体指标，建议结合低分明细继续定位局部短板。")
    return recs


def _result_score_index(results: list[EvalResult]) -> dict[tuple[str, str], dict[str, float]]:
    return {
        (result.question.id, result.mode): {
            metric: float(value)
            for metric, value in result.metrics.items()
            if _valid_metric_value(value)
        }
        for result in results
    }


def _common_report_value(reports: list[EvalReport], getter: Any) -> Any:
    values = [getter(report) for report in reports]
    return values[0] if values and all(value == values[0] for value in values) else None


def _per_question_noise(reports: list[EvalReport], metric: str) -> dict[str, Any]:
    values_by_question: dict[str, list[float]] = defaultdict(list)
    for report in reports:
        for result in report.results:
            value = result.metrics.get(metric)
            if _valid_metric_value(value):
                values_by_question[result.question.id].append(float(value))
    return {
        question_id: _series_noise_stats(values)
        for question_id, values in values_by_question.items()
        if len(values) >= 2
    }


def _series_noise_stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {"min": 0.0, "max": 0.0, "std": 0.0, "range": 0.0, "noise_floor": 0.0}
    min_value = min(values)
    max_value = max(values)
    std = statistics.stdev(values) if len(values) > 1 else 0.0
    value_range = max_value - min_value
    return {
        "min": round(min_value, 4),
        "max": round(max_value, 4),
        "std": round(std, 4),
        "range": round(value_range, 4),
        "noise_floor": round(max(std * 2, value_range), 4),
    }


def _query_type_noise(reports: list[EvalReport]) -> dict[str, Any]:
    grouped_runs: dict[str, list[list[EvalResult]]] = defaultdict(list)
    for report in reports:
        by_query_type: dict[str, list[EvalResult]] = defaultdict(list)
        for result in report.results:
            by_query_type[result.question.query_type or "unknown"].append(result)
        for query_type, items in by_query_type.items():
            grouped_runs[query_type].append(items)

    output: dict[str, Any] = {}
    for query_type, runs in grouped_runs.items():
        metrics: dict[str, Any] = {}
        all_results = [result for run in runs for result in run]
        for metric in NOISE_FLOOR_METRICS:
            aggregate_values: list[float] = []
            synthetic_reports: list[EvalReport] = []
            for index, run_results in enumerate(runs, start=1):
                summary = _metric_stats(run_results)
                mean = _nested_mean(summary, metric)
                if mean is not None:
                    aggregate_values.append(mean)
                synthetic_reports.append(
                    EvalReport(
                        run_id=f"{query_type}-{index}",
                        timestamp="",
                        total_questions=len({result.question.id for result in run_results}),
                        results=run_results,
                    )
                )
            per_question = _per_question_noise(synthetic_reports, metric)
            aggregate_stats = _series_noise_stats(aggregate_values)
            mean_question_range = statistics.fmean([item["range"] for item in per_question.values()]) if per_question else 0.0
            metrics[metric] = {
                "aggregate": aggregate_stats,
                "per_question": per_question,
                "noise_floor": round(max(aggregate_stats["std"] * 2, mean_question_range), 4),
            }
        output[query_type] = {
            "count": len({result.question.id for result in all_results}),
            "metrics": metrics,
        }
    return output


def _gain_annotation(metric: str, delta: float, noise_floor: dict[str, Any] | None) -> dict[str, Any]:
    metric_noise = (noise_floor or {}).get("metrics", {}).get(metric, {})
    floor = metric_noise.get("noise_floor")
    if not isinstance(floor, (int, float)):
        return {"noise_floor": None, "gain_threshold": None, "credibility": "-"}
    floor = round(float(floor), 4)
    gain_threshold = round(floor * 1.5, 4)
    oriented_delta = _oriented_delta(metric, delta)
    if oriented_delta > gain_threshold:
        credibility = "真增益"
        if float(metric_noise.get("max_per_question_std") or 0) > 0.3:
            credibility = "真增益（高逐题方差，结论谨慎）"
    elif oriented_delta < 0:
        credibility = "退化"
    elif oriented_delta == 0:
        credibility = "未证明/持平"
    else:
        credibility = "未证明"
    return {"noise_floor": floor, "gain_threshold": gain_threshold, "credibility": credibility}


def _oriented_delta(metric: str, delta: float) -> float:
    return -delta if metric in LOWER_IS_BETTER_METRICS else delta


def _nested_mean(stats: dict[str, Any], metric: str) -> float | None:
    value = stats.get(metric)
    if not isinstance(value, dict):
        return None
    mean = value.get("mean")
    return round(float(mean), 4) if isinstance(mean, (int, float)) else None


def _valid_metric_value(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and value >= 0


def _is_degraded(result: EvalResult) -> bool:
    summary = result.trace.get("retrieval_summary") if result.trace else None
    degradations = summary.get("degradations") if isinstance(summary, dict) else None
    return bool(degradations)


def _percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = (len(ordered) - 1) * quantile
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = index - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _fmt(value: Any) -> str:
    return "-" if value is None else f"{float(value):.4f}"


def _signed(value: float) -> str:
    return f"{value:+.4f}"


def _escape_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")[:160]


def _safe_timestamp(timestamp: str) -> str:
    return timestamp.replace(":", "").replace("-", "").replace("+", "_").replace(".", "")
