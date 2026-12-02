"""Command line entry point for offline RAG evaluation."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import subprocess
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.core.config import settings
from app.ai.embedding import get_embedding
from app.ai.llm import get_llm
from app.evaluate.dataset import (
    apply_query_variant,
    compute_dataset_fingerprint,
    export_eval_subset,
    load_corpus_snapshot,
    load_eval_dataset,
    validate_eval_dataset,
)
from app.evaluate.models import EvalReport, VALID_CATEGORIES
from app.evaluate.reporter import (
    compare_reports,
    compute_summary,
    generate_compare_markdown,
    generate_json_report,
    generate_markdown_report,
    generate_noise_floor_reports,
    load_report,
    render_compare_markdown,
)
from app.evaluate.retrieval_diagnosis import generate_diagnosis_report
from app.evaluate.runner import run_evaluation
from app.evaluate.identity import EvaluationIdentity, load_evaluation_identity
from app.evaluate.taxonomy import generate_taxonomy_reports


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(prog="python -m app.evaluate", description="Medical AI RAG 评估系统")
    parser.add_argument("--mode", choices=["rag", "llm", "agent", "retrieval-only", "all"], default="all")
    parser.add_argument("--category", choices=sorted(VALID_CATEGORIES))
    parser.add_argument("--sample", type=int, help="随机采样 N 条问题")
    parser.add_argument("--dataset", default="../data/eval/medical_rag_eval_zh.jsonl")
    parser.add_argument("--output-dir", default="../data/eval/reports")
    parser.add_argument("--collection", default=None, help="选择已存在的 KB snapshot collection")
    parser.add_argument("--compare", help="历史基线 JSON 报告路径")
    parser.add_argument("--run-id", default=None, help="指定本次运行 ID，例如 noise-run-1")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=8,
        help="并发数；DeepSeek 触发 RPM/TPM 限流时回退到 4 或更低",
    )
    parser.add_argument("--baseline-name", default=None, help="将本次报告复制为指定基线名，例如 baseline-v1.0")
    parser.add_argument("--validate-only", action="store_true", help="只校验数据集，不执行评估")
    parser.add_argument(
        "--corpus-snapshot",
        default=None,
        help="用于 absent_terms/source 合同校验的 JSON corpus snapshot；未指定时读取数据集同名 manifest",
    )
    parser.add_argument("--kg-query-types", default=None, help="逗号分隔，仅评估模式下允许触发 KG 的 query_type 列表")
    parser.add_argument("--query-variant", choices=["original", "translated", "bilingual"], default=None)
    parser.add_argument("--override", action="append", default=[], help="本次实验唯一 settings 覆盖，例如 RAG_TOP_K=5")
    parser.add_argument("--combination-id", default=None, help="S3 预注册组合 ID；允许多个已登记 override")
    parser.add_argument("--multi-doc-mode", action="store_true", help="显式启用多文献检索，以评估 per-paper cap 与 evidence matrix 链路")
    parser.add_argument(
        "--exclude-source-datasets",
        default=None,
        help="逗号分隔，评估时从检索候选中排除的 source_dataset，例如 disease_database_zh",
    )
    return parser


def main() -> int:
    """Run the CLI."""
    if len(sys.argv) > 1 and sys.argv[1] == "compare":
        return _main_compare(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "export-subset":
        return _main_export_subset(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "noise-floor":
        return _main_noise_floor(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "diagnose-retrieval":
        return _main_diagnose_retrieval(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "taxonomy":
        return _main_taxonomy(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "diagnose-aidd-answers":
        from app.evaluate.aidd_answer_diagnosis import main as diagnose_aidd_answers

        return diagnose_aidd_answers(sys.argv[2:])

    args = build_parser().parse_args()
    dataset_path = Path(args.dataset)
    corpus_text, available_sources = _load_dataset_validation_context(
        dataset_path,
        args.corpus_snapshot,
    )
    questions = load_eval_dataset(
        dataset_path,
        corpus_text=corpus_text,
        available_sources=available_sources,
    )
    stats = validate_eval_dataset(
        questions,
        corpus_text=corpus_text,
        available_sources=available_sources,
    )
    print(f"已加载 {stats['total']} 条评估问题")
    print(f"类别分布: {stats['category_counts']}")
    print(f"风险分布: {stats['risk_counts']}")

    if args.validate_only:
        return 0

    kg_query_types = _parse_csv_arg(args.kg_query_types)
    excluded_source_datasets = _parse_csv_arg(args.exclude_source_datasets)
    overrides = _parse_experiment_overrides(args.override, allow_multiple=bool(args.combination_id))
    if args.query_variant:
        questions = apply_query_variant(questions, args.query_variant)
    evaluation_identity = (
        load_evaluation_identity()
        if args.mode in {"rag", "retrieval-only", "all"}
        else None
    )
    with temporary_settings_overrides(overrides):
        results = asyncio.run(
            run_evaluation(
                questions,
                mode=args.mode,
                sample=args.sample,
                category=args.category,
                concurrency=args.concurrency,
                kg_query_types=kg_query_types,
                excluded_source_datasets=excluded_source_datasets,
                multi_doc_mode=args.multi_doc_mode,
                collection=args.collection,
                identity=evaluation_identity,
            )
        )
        report = EvalReport(
            run_id=args.run_id or uuid4().hex[:12],
            timestamp=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            total_questions=len({result.question.id for result in results}),
            results=results,
            metadata={
                "mode": args.mode,
                "category": args.category,
                "sample": args.sample,
                "dataset": str(dataset_path),
                "query_variant": args.query_variant,
                "experiment_override": overrides,
                "experiment_combination_id": args.combination_id,
                "kg_enabled": settings.RAG_KG_ENABLED,
                "kg_query_types": kg_query_types or settings.RAG_KG_ALLOWED_QUERY_TYPES,
                "excluded_source_datasets": excluded_source_datasets or [],
                "degraded": any(
                    bool(
                        (result.trace.get("retrieval_summary") or {}).get("degradations")
                    )
                    for result in results
                ),
                "degraded_question_ids": [
                    result.question.id
                    for result in results
                    if bool((result.trace.get("retrieval_summary") or {}).get("degradations"))
                ],
                "multi_doc_mode": args.multi_doc_mode,
                **build_report_metadata(
                    dataset_path,
                    evaluation_identity=evaluation_identity,
                    available_sources=available_sources,
                    collection=args.collection,
                ),
            },
        )
    report.summary = compute_summary(report.results)

    json_path = generate_json_report(report, args.output_dir)
    markdown_path = generate_markdown_report(report, args.output_dir)
    print(f"JSON 报告: {json_path}")
    print(f"Markdown 报告: {markdown_path}")

    if args.baseline_name:
        _copy_baseline(json_path, markdown_path, args.output_dir, args.baseline_name)

    if args.compare:
        baseline = load_report(args.compare)
        diff = compare_reports(report, baseline)
        compare_path = generate_compare_markdown(diff, args.output_dir)
        print(f"对比报告: {compare_path}")

    errors = report.summary.get("errors", [])
    if errors:
        print(f"完成，但存在 {len(errors)} 条单题错误。")
    else:
        print("完成。")
    return 0


_EXPERIMENT_OVERRIDE_KEYS = {
    "RAG_HYBRID_ENABLED",
    "RAG_RERANKER_ENABLED",
    "RAG_RERANK_INPUT_LIMIT",
    "RAG_TOP_K",
    "RAG_QUERY_REWRITE_ENABLED",
    "RAG_DISPLAY_MIN_SCORE",
    "RAG_SPARSE_WEIGHT",
    "RAG_DENSE_WEIGHT",
    "RAG_KG_ENABLED",
}


def _parse_experiment_overrides(values: list[str], *, allow_multiple: bool = False) -> dict[str, object]:
    if len(values) > 1 and not allow_multiple:
        raise ValueError("only one experiment override is allowed per run")
    if not values:
        return {}
    parsed: dict[str, object] = {}
    for raw_override in values:
        key, separator, raw_value = raw_override.partition("=")
        if not separator or key not in _EXPERIMENT_OVERRIDE_KEYS or key in parsed:
            raise ValueError(f"unsupported experiment override: {raw_override}")
        current = getattr(settings, key)
        if isinstance(current, bool):
            if raw_value.lower() not in {"true", "false"}:
                raise ValueError(f"{key} must be true or false")
            value: object = raw_value.lower() == "true"
        elif isinstance(current, int):
            value = int(raw_value)
        elif isinstance(current, float):
            value = float(raw_value)
        else:
            raise ValueError(f"unsupported experiment override type: {key}")
        parsed[key] = value
    return parsed


@contextmanager
def temporary_settings_overrides(overrides: dict[str, object]):
    original = {key: getattr(settings, key) for key in overrides}
    try:
        for key, value in overrides.items():
            setattr(settings, key, value)
        yield
    finally:
        for key, value in original.items():
            setattr(settings, key, value)


def build_report_metadata(
    dataset_path: str | Path,
    *,
    evaluation_identity: EvaluationIdentity | None = None,
    available_sources: set[str] | None = None,
    collection: str | None = None,
) -> dict[str, object]:
    """Build metadata from the actual lazy runtime instances."""
    llm = get_llm()
    embedding = get_embedding()
    runtime_llm = {"provider": _runtime_attr(llm, "provider_name", settings.LLM_PROVIDER), "model": _runtime_attr(llm, "model_name", getattr(llm, "model", None))}
    runtime_embedding = {
        "provider": _runtime_attr(embedding, "provider_name", settings.EMBEDDING_PROVIDER),
        "model": _runtime_attr(embedding, "model_name", None),
        "dimension": _runtime_attr(embedding, "dimension", None),
    }
    _require_match("llm.provider", settings.LLM_PROVIDER, runtime_llm["provider"])
    _require_match("llm.model", settings.LLM_CONFIG["model"], runtime_llm["model"])
    _require_match("embedding.provider", settings.EMBEDDING_PROVIDER, runtime_embedding["provider"])
    _require_match("embedding.model", _declared_embedding_model(), runtime_embedding["model"])
    _require_match("embedding.dimension", settings.EMBEDDING_DIMENSION, runtime_embedding["dimension"])
    collection_name = collection or settings.MILVUS_COLLECTION_NAME
    num_entities = _collection_num_entities(collection_name) if collection is not None else _collection_num_entities()
    metadata: dict[str, object] = {
        "dataset_fingerprint": compute_dataset_fingerprint(dataset_path),
        "kb_snapshot": _collection_snapshot_metadata(collection_name, num_entities),
        "model_config": {
            "llm": runtime_llm,
            "embedding": runtime_embedding,
                "retrieval": {
                    "top_k": settings.RAG_TOP_K,
                    "retrieval_k": settings.RAG_RETRIEVAL_K,
                    "rerank_input_limit": settings.RAG_RERANK_INPUT_LIMIT,
                    "hybrid_enabled": settings.RAG_HYBRID_ENABLED,
                    "retrieval_mode_label": settings.RAG_RETRIEVAL_MODE,
                    "retrieval_mode_behavior": "hybrid" if settings.RAG_HYBRID_ENABLED else "dense",
                    "reranker_enabled": settings.RAG_RERANKER_ENABLED,
                    "reranker_semantics": "qwen3_reranker" if settings.RAG_RERANKER_ENABLED else "keyword_reranker",
                "kg_enabled": settings.RAG_KG_ENABLED,
                "query_rewrite": {
                    "enabled": settings.RAG_QUERY_REWRITE_ENABLED,
                    "mode": settings.RAG_QUERY_REWRITE_MODE,
                },
                "display_min_score": settings.RAG_DISPLAY_MIN_SCORE,
                "display_min_score_multi_doc": settings.RAG_DISPLAY_MIN_SCORE_MULTI_DOC,
                "collection": collection or settings.MILVUS_COLLECTION_NAME,
                "reranker": {
                    "provider": settings.RERANKER_PROVIDER,
                    "model": (
                        settings.RERANKER_QWEN3_MODEL
                        if settings.RERANKER_PROVIDER.lower() == "qwen3"
                        else settings.RERANKER_MODEL
                    ),
                    "judge_prompt": settings.RERANKER_JUDGE_PROMPT,
                    "instruction": settings.RERANKER_INSTRUCTION,
                    "max_length": settings.RERANKER_MAX_LENGTH,
                },
            },
        },
        "code_version": _code_version(),
    }
    if evaluation_identity is not None:
        metadata["evaluation_identity"] = {
            "user_id": evaluation_identity.user_id,
            "team_value": evaluation_identity.team_value,
            "role": evaluation_identity.role,
        }
    return metadata


def _load_dataset_validation_context(
    dataset_path: Path,
    explicit_snapshot: str | None,
) -> tuple[str | None, set[str] | None]:
    snapshot_path = Path(explicit_snapshot) if explicit_snapshot else None
    if snapshot_path is None:
        manifest_path = dataset_path.with_suffix(".manifest.json")
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            candidate = manifest.get("corpus_snapshot")
            if candidate:
                snapshot_path = Path(str(candidate))
    if snapshot_path is None:
        return None, None
    if not snapshot_path.exists():
        project_root = Path(__file__).resolve().parents[3]
        snapshot_path = project_root / snapshot_path
    if not snapshot_path.exists():
        raise FileNotFoundError(f"corpus snapshot not found: {snapshot_path}")
    manifest_path = dataset_path.with_suffix(".manifest.json")
    selected_sources = None
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        selected_sources = {
            str(item["filename"])
            for item in manifest.get("benchmark_papers", [])
            if isinstance(item, dict) and item.get("filename")
        }
    corpus_text, available_sources = load_corpus_snapshot(
        snapshot_path,
        source_filenames=selected_sources or None,
    )
    return corpus_text, available_sources


def _runtime_attr(instance: object, name: str, fallback: object) -> object:
    value = getattr(instance, name, fallback)
    if value is None:
        raise RuntimeError(f"runtime instance does not expose {name}")
    return value


def _declared_embedding_model() -> str:
    return settings.EMBEDDING_QWEN3_MODEL if settings.EMBEDDING_PROVIDER.lower() == "qwen3" else settings.EMBEDDING_MODEL


def _require_match(key: str, declared: object, runtime: object) -> None:
    if str(declared) != str(runtime):
        raise RuntimeError(f"runtime identity mismatch for {key}: declared={declared!r}, runtime={runtime!r}")


def _code_version() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _collection_num_entities(collection: str | None = None) -> int | None:
    try:
        from pymilvus import Collection, utility

        collection_name = collection or settings.MILVUS_COLLECTION_NAME
        if utility.has_collection(collection_name):
            rows = Collection(collection_name).query(
                expr='id != ""',
                output_fields=["id"],
                limit=10001,
            )
            return len(rows)
    except Exception:
        return None
    return None


def _collection_snapshot_manifest_path(collection: str) -> Path:
    project_root = Path(__file__).resolve().parents[3]
    return project_root / "data" / "eval" / f"{collection}.manifest.json"


def _collection_snapshot_metadata(collection: str, num_entities: int | None) -> dict[str, object]:
    metadata: dict[str, object] = {
        "collection_name": collection,
        "num_entities": num_entities,
    }
    manifest_path = _collection_snapshot_manifest_path(collection)
    if not manifest_path.exists():
        return metadata
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return metadata
    if manifest.get("collection") != collection:
        return metadata
    for key in (
        "snapshot_id",
        "snapshot_manifest_hash",
        "chunk_size",
        "chunk_overlap",
        "paper_count",
        "chunk_count",
    ):
        if key in manifest:
            metadata[key] = manifest[key]
    return metadata


def _main_compare(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.evaluate compare", description="Compare two evaluation reports")
    parser.add_argument("baseline")
    parser.add_argument("current")
    parser.add_argument("--noise-floor", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args(argv)

    baseline = load_report(args.baseline)
    current = load_report(args.current)
    noise_floor = None
    if args.noise_floor:
        with Path(args.noise_floor).open("r", encoding="utf-8") as file:
            noise_floor = json.load(file)
    diff = compare_reports(current, baseline, noise_floor=noise_floor)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(render_compare_markdown(diff), encoding="utf-8")
        print(f"对比报告: {output_path}")
    else:
        compare_path = generate_compare_markdown(diff, Path(args.current).parent)
        print(f"对比报告: {compare_path}")
    return 0


def _main_noise_floor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluate noise-floor",
        description="Compute run-to-run evaluation noise floor from repeated JSON reports",
    )
    parser.add_argument("reports", nargs="+")
    parser.add_argument("--output-dir", default="../data/eval/reports")
    parser.add_argument("--name", default="noise-floor", help="输出文件基名，例如 noise-floor-v2.5")
    args = parser.parse_args(argv)

    reports = [load_report(path) for path in args.reports]
    json_path, md_path = generate_noise_floor_reports(reports, args.output_dir, name=args.name)
    print(f"噪声地板 JSON: {json_path}")
    print(f"噪声地板 Markdown: {md_path}")
    return 0


def _main_taxonomy(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluate taxonomy",
        description="Generate deterministic bad-case taxonomy from an evaluation JSON report",
    )
    parser.add_argument("report")
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args(argv)
    output_dir = args.output_dir or str(Path(args.report).parent)
    json_path, md_path = generate_taxonomy_reports(args.report, output_dir)
    print(f"Taxonomy JSON: {json_path}")
    print(f"Taxonomy Markdown: {md_path}")
    return 0


def _main_diagnose_retrieval(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluate diagnose-retrieval",
        description="Generate a retrieval diagnosis report scaffold from a baseline JSON report",
    )
    parser.add_argument("report")
    parser.add_argument("--output", default="../docs/qa/RETRIEVAL-DIAGNOSIS-V22.md")
    parser.add_argument("--max-non-emergency", type=int, default=20)
    args = parser.parse_args(argv)

    report = load_report(args.report)
    output = generate_diagnosis_report(report, args.output, max_non_emergency=args.max_non_emergency)
    print(f"检索诊断报告: {output}")
    return 0


def _main_export_subset(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluate export-subset",
        description="Export a deterministic JSONL subset for reproducible evaluation",
    )
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--sample", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args(argv)

    subset = export_eval_subset(args.dataset, args.output, sample=args.sample, seed=args.seed)
    print(f"已导出 {len(subset)} 条评估问题: {args.output}")
    return 0


def _copy_baseline(json_path: str, markdown_path: str, output_dir: str, baseline_name: str) -> None:
    output = Path(output_dir)
    baseline_json = output / f"{baseline_name}.json"
    baseline_md = output / f"{baseline_name}.md"
    shutil.copyfile(json_path, baseline_json)
    shutil.copyfile(markdown_path, baseline_md)
    print(f"基线 JSON: {baseline_json}")
    print(f"基线 Markdown: {baseline_md}")


def _parse_csv_arg(value: str | None) -> list[str] | None:
    if value is None:
        return None
    items = [item.strip() for item in value.split(",") if item.strip()]
    return items or None


if __name__ == "__main__":
    raise SystemExit(main())
