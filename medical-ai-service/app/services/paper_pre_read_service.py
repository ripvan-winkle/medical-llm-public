import json
from hashlib import sha256
from typing import Any

from pydantic import ValidationError

from app.schemas.paper import PaperPreReadDraft

_SECTION_ORDER = ("abstract", "introduction", "methods", "results", "discussion")


def build_pre_read_section_index(sections: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Return the single sorted, nonempty section mapping used by S anchors."""
    indexed: list[tuple[int, dict[str, Any]]] = []
    for original_index, section in enumerate(sections or []):
        if not isinstance(section, dict) or not str(section.get("text") or "").strip():
            continue
        indexed.append((original_index, section))

    def sort_key(item: tuple[int, dict[str, Any]]) -> tuple[int, int, int]:
        original_index, section = item
        key = str(section.get("key") or "").casefold()
        page_start = section.get("page_start")
        return (
            _SECTION_ORDER.index(key) if key in _SECTION_ORDER else len(_SECTION_ORDER),
            page_start if isinstance(page_start, int) and page_start > 0 else 0,
            original_index,
        )

    return [section for _, section in sorted(indexed, key=sort_key)]


def build_pre_read_input(sections: list[dict[str, Any]] | None, limit: int) -> str:
    selected = build_pre_read_section_index(sections)
    blocks: list[str] = []
    for section in selected:
        text = str(section.get("text") or "").strip()
        title = str(section.get("title") or section.get("key") or "Section")
        page_start, page_end = section.get("page_start"), section.get("page_end")
        page_range = f"p.{page_start or '?'}" if page_start == page_end or not page_end else f"p.{page_start or '?'}-{page_end}"
        blocks.append(f"## S{len(blocks) + 1} | {title} ({page_range})\n{text[:limit]}")
    if not blocks:
        raise ValueError("论文没有可供预读的已解析章节")
    return "\n\n".join(blocks)


def build_pre_read_fingerprint(sections: list[dict[str, Any]] | None, focus_direction: str | None, prompt_version: str) -> str:
    payload = json.dumps({"sections": sections or [], "focus_direction": focus_direction or "", "prompt_version": prompt_version}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def build_pre_read_messages(source: str, focus_direction: str | None) -> list[dict[str, str]]:
    direction = focus_direction or "未设置；请根据论文本身给出通用相关性评估。"
    schema = json.dumps(PaperPreReadDraft.model_json_schema(), ensure_ascii=False)
    return [
        {"role": "system", "content": "你是医学 AI 论文预读助手。仅依据给定论文片段，输出一个符合 JSON Schema 的 JSON 对象；recommended_sections 的 section_title 必须逐字复制每个 ## 行中竖线后的章节标题（不含页码），page_range 留空字符串。全景字段中每项 evidence_sections 只能使用输入中的精确 S 编号（如 S3）；没有可靠支持时 text 留空且 evidence_sections 为空。不得编造章节、页码、数值、比较、因果或医疗建议，不得输出 Markdown。"},
        {"role": "user", "content": f"关注方向：{direction}\n\n请回答：值不值得读、与方向什么关系、哪里值得精读。相关性只可为 high/partial/low，reason 不超过80字。用户关注方向不是论文 AI 分类。paper_type 只能是 clinical、medical_imaging、pharmacology、review_or_reanalysis、unknown 或 original_research；只有原文足以支持时选择前四类，否则选 unknown，禁止自行创作泛化类别。论文主题、方法标签和语言也只在原文可支持时填写。\n\nJSON Schema：{schema}\n\n论文片段：\n{source}"},
    ]


def parse_pre_read_response(response: str) -> dict[str, Any]:
    value = response.strip()
    if value.startswith("```"):
        value = value.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    try:
        payload = json.loads(value)
        _truncate_display_fields(payload)
        return PaperPreReadDraft.model_validate(payload).model_dump(mode="json")
    except ValidationError as exc:
        fields = ", ".join(".".join(str(part) for part in error["loc"]) for error in exc.errors())
        raise ValueError(f"AI 预读结果格式无效（字段：{fields}）") from exc


def _truncate_display_fields(payload: Any) -> None:
    if not isinstance(payload, dict):
        return
    for field, limit in {
        "paper_title": 512,
        "summary_one_line": 80,
        "research_background": 200,
        "core_method": 200,
        "main_results": 200,
        "limitations": 150,
    }.items():
        if isinstance(payload.get(field), str):
            payload[field] = payload[field][:limit]
    relevance = payload.get("relevance")
    if isinstance(relevance, dict) and isinstance(relevance.get("reason"), str):
        relevance["reason"] = relevance["reason"][:80]
    sections = payload.get("recommended_sections")
    if isinstance(sections, list):
        for section in sections:
            if not isinstance(section, dict):
                continue
            for field, limit in {"section_title": 50, "page_range": 80, "reason": 60}.items():
                if isinstance(section.get(field), str):
                    section[field] = section[field][:limit]
