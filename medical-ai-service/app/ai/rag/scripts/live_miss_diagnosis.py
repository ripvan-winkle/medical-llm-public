"""Diagnose why the seven user-facing example questions miss the live RAG path."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from app.ai.rag.reranker import get_reranker
from app.ai.vector_store import get_vector_store
from app.core.config import settings

RECOMMENDED_QUESTIONS = (
    "根据知识库，高血压的治疗指南是什么？",
    "这篇文献中报告了哪些药物不良反应？",
    "新冠肺炎与急性呼吸窘迫综合征的关联研究进展？",
    "某中药复方治疗2型糖尿病的药理学机制？",
    "这篇文献中提到的治疗方案有哪些？",
    "根据知识库，高血压的用药注意事项是什么？",
    "论文中报告的副作用发生率是多少？",
)


def _scores(documents: list[dict[str, Any]], key: str) -> list[float]:
    return [round(float(document.get(key) or 0), 4) for document in documents[:3]]


def diagnose_question(
    question: str,
    *,
    vector_store: Any,
    reranker: Any,
    min_score: float,
    top_k: int = 10,
) -> dict[str, Any]:
    """Capture the same candidate, rerank, and threshold stages used by live RAG."""
    raw_docs = vector_store.similarity_search(question, top_k=top_k)
    reranked_docs = reranker.rerank(question, raw_docs)
    live_filter_scores = _scores(reranked_docs, "score")
    passed = any(score >= min_score for score in live_filter_scores)
    top_metadata = (reranked_docs[0].get("metadata") or {}) if reranked_docs else {}
    return {
        "query": question,
        "raw_scores": _scores(raw_docs, "score"),
        "reranked_scores": _scores(reranked_docs, "rerank_score"),
        "live_filter_scores": live_filter_scores,
        "passed_min_score": passed,
        "fallback_triggered": not passed,
        "top_filename": top_metadata.get("filename") or "",
        "top_content_preview": str(reranked_docs[0].get("content") or "")[:160] if reranked_docs else "",
        "kb_has_topic": "待人工判断",
    }


def render_markdown(rows: list[dict[str, Any]], *, min_score: float) -> str:
    lines = [
        "# V2.2 Live 推荐问题未命中诊断",
        "",
        f"- 当前 `RAG_MIN_SCORE`: `{min_score:.2f}`",
        "- 说明：live 路径实际按原始 `score` 过滤；`rerank_score` 仅用于排序，二者均在下表记录。",
        "",
        "| 题目 | raw top-3 | reranked top-3 | live filter top-3 | 达标? | 兜底? | KB 有内容? | top 文件 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        question = row["query"].replace("|", "\\|")
        filename = str(row["top_filename"]).replace("|", "\\|")
        lines.append(
            f"| {question} | {row['raw_scores']} | {row['reranked_scores']} | "
            f"{row['live_filter_scores']} | {'是' if row['passed_min_score'] else '否'} | "
            f"{'是' if row['fallback_triggered'] else '否'} | {row['kb_has_topic']} | {filename} |"
        )
    lines.extend(
        [
            "",
            "## 内容预览（用于人工判断 KB 是否覆盖主题）",
            "",
        ]
    )
    for index, row in enumerate(rows, start=1):
        preview = row["top_content_preview"].replace("\n", " ").strip() or "无结果"
        lines.append(f"{index}. `{row['query']}`：{preview}")
    lines.extend(
        [
            "",
            "## 根因结论",
            "",
            "待人工完成 `KB 有内容?` 判断后，按 REQ-V22-QUICKFIX §2.2 归类为“阈值太严”/“内容缺失”/“混合”。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="../docs/qa/LIVE-MISS-DIAGNOSIS-V22.md")
    parser.add_argument("--json-output", default="../data/eval/reports/live-miss-diagnosis-v22.json")
    parser.add_argument("--min-score", type=float, default=settings.RAG_MIN_SCORE)
    args = parser.parse_args()

    vector_store = get_vector_store()
    reranker = get_reranker()
    rows = [
        diagnose_question(
            question,
            vector_store=vector_store,
            reranker=reranker,
            min_score=args.min_score,
        )
        for question in RECOMMENDED_QUESTIONS
    ]
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_markdown(rows, min_score=args.min_score), encoding="utf-8")
    json_output = Path(args.json_output)
    json_output.parent.mkdir(parents=True, exist_ok=True)
    json_output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Markdown: {output}")
    print(f"JSON: {json_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
