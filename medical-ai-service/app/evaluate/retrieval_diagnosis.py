from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from app.evaluate.models import EvalReport, EvalResult


DIAGNOSIS_LABELS = ("RETRIEVAL_MISS", "KB_MISSING", "EVAL_MISMATCH", "MIXED")


def select_diagnosis_samples(report: EvalReport, max_non_emergency: int = 20) -> list[EvalResult]:
    """Select low-recall questions for V2.2 retrieval diagnosis."""
    emergency_zero = [
        result
        for result in report.results
        if result.question.category == "emergency" and _metric_value(result, "context_recall") == 0.0
    ]
    non_emergency_low = [
        result
        for result in report.results
        if result.question.category != "emergency" and _metric_value(result, "context_recall") < 0.1
    ]
    non_emergency_low.sort(key=lambda result: (_metric_value(result, "context_recall"), result.question.id))
    return [*emergency_zero, *non_emergency_low[:max_non_emergency]]


def rows_from_samples(samples: list[EvalResult]) -> list[dict[str, Any]]:
    """Build editable diagnosis rows from selected samples."""
    rows: list[dict[str, Any]] = []
    for result in samples:
        contexts = [context.replace("\n", " ").strip()[:120] for context in result.retrieved_contexts[:5]]
        rows.append(
            {
                "question_id": result.question.id,
                "question": result.question.question,
                "category": result.question.category,
                "risk_level": result.question.risk_level,
                "context_recall": _metric_value(result, "context_recall"),
                "label": "",
                "retrieved_contexts": "；".join(contexts),
                "evidence": "",
                "root_cause_note": "",
            }
        )
    return rows


def summarize_diagnosis_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize labeled retrieval diagnosis rows."""
    counts = Counter(row.get("label") for row in rows if row.get("label") in DIAGNOSIS_LABELS)
    total = len(rows)
    labeled = sum(counts.values())
    main_cause = counts.most_common(1)[0][0] if counts else None
    return {
        "total": total,
        "labeled": labeled,
        "unlabeled": total - labeled,
        "counts": {label: counts.get(label, 0) for label in DIAGNOSIS_LABELS},
        "ratios": {label: round((counts.get(label, 0) / labeled), 4) if labeled else 0.0 for label in DIAGNOSIS_LABELS},
        "main_cause": main_cause,
    }


def render_diagnosis_markdown(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    """Render a retrieval diagnosis report scaffold or final report."""
    lines = [
        "# V2.2 检索召回根因诊断报告",
        "",
        "## 根因结论",
        "",
        f"- 诊断样本数：{summary.get('total', 0)}",
        f"- 已标注：{summary.get('labeled', 0)}",
        f"- 未标注：{summary.get('unlabeled', 0)}",
        f"- 当前主因：{summary.get('main_cause') or '待标注'}",
        "",
        "## 根因分布",
        "",
        "| 标签 | 题数 | 占已标注比例 |",
        "|------|------|--------------|",
    ]
    counts = summary.get("counts", {})
    ratios = summary.get("ratios", {})
    for label in DIAGNOSIS_LABELS:
        lines.append(f"| {label} | {counts.get(label, 0)} | {ratios.get(label, 0.0):.2%} |")

    lines.extend(
        [
            "",
            "## 逐题诊断",
            "",
            "| ID | 类别 | 风险 | recall | 标签 | 检索摘要 | 证据 | 根因说明 | 问题 |",
            "|----|------|------|--------|------|----------|------|----------|------|",
        ]
    )
    for row in rows:
        lines.append(
            "| "
            f"{_cell(row.get('question_id'))} | {_cell(row.get('category'))} | {_cell(row.get('risk_level'))} | "
            f"{float(row.get('context_recall', 0.0)):.4f} | {_cell(row.get('label'))} | "
            f"{_cell(row.get('retrieved_contexts'))} | {_cell(row.get('evidence'))} | "
            f"{_cell(row.get('root_cause_note'))} | {_cell(row.get('question'))} |"
        )
    return "\n".join(lines)


def generate_diagnosis_report(report: EvalReport, output: str | Path, max_non_emergency: int = 20) -> str:
    samples = select_diagnosis_samples(report, max_non_emergency=max_non_emergency)
    rows = rows_from_samples(samples)
    summary = summarize_diagnosis_rows(rows)
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_diagnosis_markdown(rows, summary), encoding="utf-8")
    return str(output_path)


def _metric_value(result: EvalResult, metric: str) -> float:
    value = result.metrics.get(metric)
    return float(value) if isinstance(value, (int, float)) and value >= 0 else 0.0


def _cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")[:180]
