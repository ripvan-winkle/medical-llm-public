"""针对单条 query 的命中/展示门槛/延迟诊断探针。

背景：live agent-chat 里，文档能过 RAG_MIN_SCORE 的稠密初筛，却在
RAG_DISPLAY_MIN_SCORE 的重排展示门槛被剔除，导致 citations 为空、降级
成通用回答（fallback_reason="below_display_threshold"）。仓库里旧的
live_miss_diagnosis.py 只按原始 score 判 passed，没建模展示门槛，会误报
"passed"，不能用来确认这个问题。本探针直接打印每个候选的
dense_score / rerank_score，并标出谁过/不过 RAG_DISPLAY_MIN_SCORE，同时
分别计时 retrieve 与完整 build_query_plan，把"命中"和"延迟"两件事一次看清。

用法（在 medical-ai-service 目录、medical 环境下）：

    conda run --no-capture-output -n medical \
        python -m app.ai.rag.scripts.aidd_hit_probe \
        --question "请简要介绍下 aidd" \
        --collection <该课题对应的 collection>

collection 不传则用默认 collection（settings.MILVUS_COLLECTION_NAME）。
要复现页面那次未命中，请传入当时课题绑定的 collection。
身份默认取 EVALUATION_USER_ID，可用 --user-id/--team-value/--role 覆盖。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

from app.core.config import settings


DEFAULT_QUESTION = "请简要介绍下 aidd"
REQUIRED_CLEAN_PAIR_FIELDS = {"id", "topic", "query", "relevant_text", "unrelated_text"}


def load_clean_pairs(path: Path) -> list[dict[str, str]]:
    try:
        pairs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load clean pairs: {path}") from exc
    if not isinstance(pairs, list) or not pairs:
        raise ValueError("clean pairs must be a non-empty JSON list")
    if any(not isinstance(pair, dict) or not REQUIRED_CLEAN_PAIR_FIELDS <= pair.keys() for pair in pairs):
        raise ValueError("clean pair has missing required fields")
    return [{field: str(pair[field]) for field in REQUIRED_CLEAN_PAIR_FIELDS} for pair in pairs]


def score_clean_pairs(pairs: list[dict[str, str]], reranker: Any) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for pair in pairs:
        ranked = reranker.rerank(
            pair["query"],
            [
                {"label": "relevant", "content": pair["relevant_text"]},
                {"label": "unrelated", "content": pair["unrelated_text"]},
            ],
        )
        scores = {str(item["label"]): float(item["rerank_score"]) for item in ranked}
        relevant_score = scores["relevant"]
        unrelated_score = scores["unrelated"]
        rows.append(
            {
                "id": pair["id"],
                "topic": pair["topic"],
                "relevant_score": relevant_score,
                "unrelated_score": unrelated_score,
                "direction_correct": relevant_score > unrelated_score,
            }
        )
    failures = sum(not row["direction_correct"] for row in rows)
    return {
        "summary": {"count": len(rows), "direction_failures": failures, "healthy": failures == 0},
        "pairs": rows,
    }


def write_clean_pair_report(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _resolve_identity(args: argparse.Namespace) -> tuple[int, str, str]:
    if args.user_id is not None and args.team_value and args.role:
        return args.user_id, args.team_value, args.role
    from app.evaluate.identity import load_evaluation_identity

    identity = load_evaluation_identity()
    return (
        args.user_id if args.user_id is not None else identity.user_id,
        args.team_value or identity.team_value,
        args.role or identity.role,
    )


def _fmt(value: Any) -> str:
    if value is None:
        return "  -   "
    return f"{float(value):.4f}"


def _pmcid_or_file(citation: Any) -> str:
    meta = getattr(citation, "metadata", None) or {}
    return str(meta.get("pmcid") or getattr(citation, "filename", None) or "?")


def _probe_citation(citation: Any, display_gate: float) -> dict[str, Any]:
    dense_score = getattr(citation, "score", None)
    rerank_score = getattr(citation, "rerank_score", None)
    gate_score = rerank_score if rerank_score is not None else dense_score
    return {
        "pmcid": _pmcid_or_file(citation),
        "dense_score": dense_score,
        "rerank_score": rerank_score,
        "displayed": gate_score is not None and float(gate_score) >= display_gate,
    }


def write_probe_report(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


async def _run(args: argparse.Namespace) -> int:
    import sys
    try:
        reconfigure = getattr(sys.stdout, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(line_buffering=True)
    except Exception:
        pass
    from app.ai.rag.rag_service import rag_service

    if getattr(args, "clean_pairs", None):
        from app.ai.rag.reranker import get_reranker

        report = score_clean_pairs(load_clean_pairs(args.clean_pairs), get_reranker())
        if getattr(args, "output", None):
            write_clean_pair_report(report, args.output)
        print(json.dumps(report["summary"], ensure_ascii=False))
        return 0 if report["summary"]["healthy"] else 1

    user_id, team_value, role = _resolve_identity(args)
    collection = args.collection or settings.MILVUS_COLLECTION_NAME
    if args.candidate_limit is not None:
        settings.RAG_RETRIEVAL_CANDIDATE_LIMIT = args.candidate_limit

    if getattr(args, "plan_output", None):
        t0 = time.monotonic()
        plan = await rag_service.build_query_plan(
            args.question,
            user_id=user_id,
            team_value=team_value,
            role=role,
            collection=collection,
        )
        citations = list(getattr(plan, "citations", []) or [])
        write_probe_report(
            {
                "question": args.question,
                "collection": collection,
                "plan_ms": (time.monotonic() - t0) * 1000,
                "citations": [_probe_citation(citation, settings.RAG_DISPLAY_MIN_SCORE) for citation in citations],
                "used_knowledge_base": bool(getattr(plan, "used_knowledge_base", False)),
                "fallback_reason": getattr(plan, "fallback_reason", None),
                "contextual_query": getattr(plan, "contextual_query", None),
                "rewritten_queries": list(getattr(plan, "rewritten_queries", []) or [args.question]),
            },
            args.plan_output,
        )
        return 0

    print("=" * 78)
    print("AIDD 命中/延迟探针")
    print("=" * 78)
    print(f"question           : {args.question!r}")
    print(f"collection         : {collection}")
    print(f"identity           : user_id={user_id} team={team_value} role={role}")
    print("-- 当前门槛 --------------------------------------------------------")
    print(f"RAG_MIN_SCORE            = {settings.RAG_MIN_SCORE}   (卡稠密 score)")
    print(f"RAG_DISPLAY_MIN_SCORE    = {settings.RAG_DISPLAY_MIN_SCORE}   (卡重排 rerank_score = 展示门槛)")
    print(f"RAG_RETRIEVAL_CANDIDATE_LIMIT = {settings.RAG_RETRIEVAL_CANDIDATE_LIMIT}   (重排候选量 → 主要影响延迟)")
    print(f"RERANKER_PROVIDER={settings.RERANKER_PROVIDER} DEVICE={settings.RERANKER_DEVICE} MAX_LEN={settings.RERANKER_MAX_LENGTH}")
    print()

    # 1) 只看检索+重排（不含答案生成 LLM），拿到每个候选的两套分数
    print(
        f"[retrieve] 开始检索+重排（provider={settings.RERANKER_PROVIDER} "
        f"device={settings.RERANKER_DEVICE} candidates={settings.RAG_RETRIEVAL_CANDIDATE_LIMIT}）… "
        f"首次会冷加载重排模型，CPU 上可能数十秒~数分钟，请勿中断",
        flush=True,
    )
    t0 = time.monotonic()
    citations = await rag_service.retrieve(
        args.question,
        user_id=user_id,
        team_value=team_value,
        role=role,
        collection=collection,
        final_top_k=args.top_k,
    )
    retrieve_ms = (time.monotonic() - t0) * 1000
    display_gate = settings.RAG_DISPLAY_MIN_SCORE

    print(f"[retrieve] 返回 {len(citations)} 个候选，用时 {retrieve_ms:.0f} ms")
    print("（retrieve 已按 RAG_MIN_SCORE 过滤稠密分；下面看谁能过展示门槛）")
    print()
    header = f"{'#':>2}  {'dense':>7}  {'rerank':>7}  {'过展示门槛?':>10}  来源"
    print(header)
    print("-" * len(header))
    citation_rows = [_probe_citation(citation, display_gate) for citation in citations]
    passed = 0
    for i, c in enumerate(citations, start=1):
        dense = getattr(c, "score", None)
        rr = getattr(c, "rerank_score", None)
        gate_value = rr if rr is not None else dense
        ok = gate_value is not None and float(gate_value) >= display_gate
        passed += int(ok)
        mark = "✅ 是" if ok else "❌ 否"
        print(f"{i:>2}  {_fmt(dense)}  {_fmt(rr)}  {mark:>10}  {_pmcid_or_file(c)}")
    print()
    print(f"[结论-命中] 过展示门槛(≥{display_gate})的候选：{passed}/{len(citations)}")
    if citations and passed == 0:
        print("  → 典型 below_display_threshold：检索到了但重排分不够 → 会降级成通用回答。")
        print(f"  → 把 RAG_DISPLAY_MIN_SCORE 降到能覆盖上面 rerank 分的位置即可命中（当前 {display_gate}）。")
    elif not citations:
        print("  → 一个候选都没有：属于 no_retrieval_candidates（稠密/权限/collection 层面），不是展示门槛问题。")
    print()

    report = {
        "question": args.question,
        "collection": collection,
        "display_min_score": display_gate,
        "retrieve_ms": retrieve_ms,
        "citations": citation_rows,
    }
    if getattr(args, "probe_output", None):
        write_probe_report(report, args.probe_output)

    if not getattr(args, "skip_plan", False):
        # 2) 完整 build_query_plan（含未命中时的兜底 LLM 串行调用），量真实延迟
        t1 = time.monotonic()
        plan = await rag_service.build_query_plan(
            args.question,
            user_id=user_id,
            team_value=team_value,
            role=role,
            collection=collection,
        )
        plan_ms = (time.monotonic() - t1) * 1000
        print(f"[build_query_plan] 用时 {plan_ms:.0f} ms")
        print(f"  used_knowledge_base = {getattr(plan, 'used_knowledge_base', None)}")
        print(f"  fallback_reason     = {getattr(plan, 'fallback_reason', None)}")
        print(f"  展示 citations 数    = {len(getattr(plan, 'citations', []) or [])}")
        print(f"  rewritten_queries   = {getattr(plan, 'rewritten_queries', None)}")
        print()
        print("[结论-延迟] retrieve(检索+重排) 与 build_query_plan(含兜底LLM) 的差值 = 兜底 LLM 串行开销。")
        print("  若 retrieve 本身就占大头 → 是重排 100 候选 × CPU 的问题（降候选量/上 mps/加 shortlist）。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--collection", default=None)
    parser.add_argument("--top-k", type=int, default=10, help="展示多少个候选的分数（诊断用，默认10）")
    parser.add_argument("--candidate-limit", type=int, default=None,
                        help="仅本次诊断进程内覆盖 RAG_RETRIEVAL_CANDIDATE_LIMIT（不改 .env / 生产，用于拿到基线）")
    parser.add_argument("--user-id", type=int, default=None)
    parser.add_argument("--team-value", default=None)
    parser.add_argument("--role", default=None)
    parser.add_argument("--clean-pairs", type=Path, help="运行版本化 reranker clean-pair 集，不触发检索")
    parser.add_argument("--output", type=Path, help="clean-pair JSON 报告路径")
    parser.add_argument("--probe-output", type=Path, help="写入单题检索 JSON 结果")
    parser.add_argument("--plan-output", type=Path, help="写入单题真实查询计划 JSON 结果")
    parser.add_argument("--skip-plan", action="store_true", help="只执行检索与重排，不调用 build_query_plan")
    return parser


def main(argv: list[str] | None = None) -> int:
    import sys
    import traceback
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except Exception:
        print("[probe-error] 探针在执行中抛出异常（以下为真实堆栈）：", flush=True)
        traceback.print_exc()
        sys.stdout.flush()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
