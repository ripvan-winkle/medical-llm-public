"""Conservative structure-aware splitting for text-layer PDFs."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from app.services.text_splitter_service import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    split_text,
)

HEADER_FOOTER_EDGE_LINES = 2
HEADER_FOOTER_MIN_REPETITIONS = 3
HEADER_FOOTER_MAX_LENGTH = 160
SECTION_HEADING_MAX_LENGTH = 80
SUBMISSION_EDGE_LINES = 4
SUBMISSION_LINE_MAX_LENGTH = 200
UNUSABLE_TEXT_MIN_SUSPICIOUS_CHARS = 100
# pypdf preserves more Latin fragments than PyPDF2 for broken CJK font subsets;
# the fixture regression floor keeps that known unusable text layer rejected.
UNUSABLE_TEXT_MIN_SUSPICIOUS_RATIO = 0.08
UNUSABLE_TEXT_MAX_CJK_CHARS = 5
UNUSABLE_TEXT_ERROR = (
    "无法从该 PDF 提取有效文字层，可能是扫描件或字体子集缺少映射表，"
    "请重新导出或更换版本后再上传"
)
EXCLUDED_SECTION_LABELS = frozenset({"references", "acknowledgements"})
NUMBERED_CITATION_PATTERN = re.compile(r"^\s*\[\d{1,3}\]\s+")
IMPLICIT_REFERENCE_MIN_CITATIONS = 3
SUBMISSION_LINE_PATTERNS = (
    re.compile(r"^(?:received|accepted|revised)\s*[:：]", re.IGNORECASE),
    re.compile(r"^(?:收稿日期|修回日期|录用日期|基金项目|基金资助|作者简介)\s*[:：]"),
)

SECTION_ALIASES = {
    "abstract": {"abstract", "摘要"},
    "introduction": {"introduction", "引言", "背景"},
    "methods": {
        "methods",
        "method",
        "materials and methods",
        "patients and methods",
        "方法",
        "材料与方法",
        "研究方法",
    },
    "results": {"results", "result", "结果"},
    "discussion": {"discussion", "讨论"},
    "conclusion": {"conclusion", "conclusions", "结论"},
    "references": {"references", "reference", "参考文献"},
    "acknowledgements": {
        "acknowledgements",
        "acknowledgments",
        "acknowledgement",
        "acknowledgment",
        "致谢",
    },
}


@dataclass(frozen=True)
class PaperPage:
    number: int
    text: str


@dataclass(frozen=True)
class _Section:
    label: str | None
    lines: tuple[tuple[int, str], ...]


def _is_cjk(character: str) -> bool:
    codepoint = ord(character)
    return (
        0x3400 <= codepoint <= 0x4DBF
        or 0x4E00 <= codepoint <= 0x9FFF
        or 0xF900 <= codepoint <= 0xFAFF
    )


def _is_suspicious_script(character: str) -> bool:
    codepoint = ord(character)
    if 0xE000 <= codepoint <= 0xF8FF:
        return True
    if not character.isalpha() or _is_cjk(character):
        return False
    return "LATIN" not in unicodedata.name(character, "")


def validate_pdf_text_layer(
    pages: list[PaperPage],
    *,
    filename: str,
) -> None:
    """Reject strongly garbled text layers without penalizing valid papers."""
    if not any(_is_cjk(character) for character in filename):
        return
    text = "".join(page.text for page in pages)
    cjk_count = sum(_is_cjk(character) for character in text)
    suspicious_count = sum(_is_suspicious_script(character) for character in text)
    letter_count = sum(character.isalpha() for character in text)
    suspicious_ratio = suspicious_count / max(letter_count, 1)
    if (
        cjk_count <= UNUSABLE_TEXT_MAX_CJK_CHARS
        and suspicious_count >= UNUSABLE_TEXT_MIN_SUSPICIOUS_CHARS
        and suspicious_ratio >= UNUSABLE_TEXT_MIN_SUSPICIOUS_RATIO
    ):
        raise ValueError(UNUSABLE_TEXT_ERROR)


def _normalize_edge_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip()


def _edge_candidates(lines: list[str]) -> set[str]:
    nonempty = [line for line in lines if _normalize_edge_line(line)]
    edges = nonempty[:HEADER_FOOTER_EDGE_LINES] + nonempty[-HEADER_FOOTER_EDGE_LINES:]
    return {
        normalized
        for line in edges
        if (normalized := _normalize_edge_line(line))
        and len(normalized) <= HEADER_FOOTER_MAX_LENGTH
    }


def _repeated_edge_lines(pages: list[PaperPage]) -> set[str]:
    counts: Counter[str] = Counter()
    for page in pages:
        counts.update(_edge_candidates(page.text.splitlines()))
    return {
        line
        for line, count in counts.items()
        if count >= HEADER_FOOTER_MIN_REPETITIONS
    }


def _clean_pages(pages: list[PaperPage]) -> list[PaperPage]:
    repeated = _repeated_edge_lines(pages)
    cleaned: list[PaperPage] = []
    for page_index, page in enumerate(pages):
        lines = page.text.splitlines()
        edge_indexes = set(range(min(HEADER_FOOTER_EDGE_LINES, len(lines))))
        edge_indexes.update(range(max(0, len(lines) - HEADER_FOOTER_EDGE_LINES), len(lines)))
        submission_indexes: set[int] = set()
        if page_index == 0:
            submission_indexes.update(range(min(SUBMISSION_EDGE_LINES, len(lines))))
        if page_index == len(pages) - 1:
            submission_indexes.update(
                range(max(0, len(lines) - SUBMISSION_EDGE_LINES), len(lines))
            )
        kept = [
            line
            for index, line in enumerate(lines)
            if not (
                index in edge_indexes
                and _normalize_edge_line(line) in repeated
            )
            and not (
                index in submission_indexes
                and len(_normalize_edge_line(line)) <= SUBMISSION_LINE_MAX_LENGTH
                and any(
                    pattern.search(_normalize_edge_line(line))
                    for pattern in SUBMISSION_LINE_PATTERNS
                )
            )
        ]
        cleaned.append(PaperPage(page.number, "\n".join(kept)))
    return cleaned


def _normalize_heading(line: str) -> str:
    normalized = re.sub(r"^\s*(?:\d+(?:\.\d+)*)?[.)、:\s-]*", "", line)
    normalized = re.sub(r"[:：.\s]+$", "", normalized)
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def _section_label(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > SECTION_HEADING_MAX_LENGTH:
        return None
    normalized = _normalize_heading(stripped)
    for label, aliases in SECTION_ALIASES.items():
        if normalized in aliases:
            return label
    return None


def _parse_section_line(line: str) -> tuple[str | None, str]:
    label = _section_label(line)
    if label is not None:
        return label, ""
    stripped = line.strip()
    for candidate, aliases in SECTION_ALIASES.items():
        for alias in sorted(aliases, key=len, reverse=True):
            prefix = re.match(
                rf"^\s*(?:\d+(?:\.\d+)*)?[.)、\s-]*{re.escape(alias)}\s*[:：]\s*(.+)$",
                stripped,
                re.IGNORECASE,
            )
            if prefix:
                return candidate, prefix.group(1).strip()
    suffix = re.search(r"(REFERENCES|ACKNOWLEDGEMENTS|ACKNOWLEDGMENTS)\s*$", stripped)
    if suffix:
        return (
            "references"
            if suffix.group(1) == "REFERENCES"
            else "acknowledgements",
            "",
        )
    return None, stripped


def _detect_sections(pages: list[PaperPage]) -> list[_Section]:
    sections: list[_Section] = []
    current_label: str | None = None
    current_lines: list[tuple[int, str]] = []
    for page_index, page in enumerate(pages):
        page_lines = page.text.splitlines()
        implicit_reference_page = (
            page_index >= len(pages) // 2
            and sum(bool(NUMBERED_CITATION_PATTERN.match(line)) for line in page_lines)
            >= IMPLICIT_REFERENCE_MIN_CITATIONS
        )
        for line in page_lines:
            if (
                implicit_reference_page
                and current_label != "references"
                and NUMBERED_CITATION_PATTERN.match(line)
            ):
                if current_lines:
                    sections.append(_Section(current_label, tuple(current_lines)))
                current_label = "references"
                current_lines = []
            label, remainder = _parse_section_line(line)
            if label is not None:
                if current_lines:
                    sections.append(_Section(current_label, tuple(current_lines)))
                current_label = label
                current_lines = []
                if remainder:
                    current_lines.append((page.number, remainder))
                continue
            if remainder:
                current_lines.append((page.number, remainder))
    if current_lines:
        sections.append(_Section(current_label, tuple(current_lines)))
    return sections


def _section_text_and_page_spans(
    section: _Section,
) -> tuple[str, list[tuple[int, int, int]]]:
    parts: list[str] = []
    spans: list[tuple[int, int, int]] = []
    offset = 0
    for page_number, line in section.lines:
        if parts:
            parts.append("\n")
            offset += 1
        start = offset
        parts.append(line)
        offset += len(line)
        spans.append((start, offset, page_number))
    return "".join(parts), spans


def _chunk_page_range(
    start: int,
    end: int,
    spans: list[tuple[int, int, int]],
) -> tuple[int | None, int | None]:
    page_numbers = [
        page_number
        for span_start, span_end, page_number in spans
        if span_end > start and span_start < end
    ]
    if not page_numbers:
        return None, None
    return min(page_numbers), max(page_numbers)


def split_paper_pages(
    pages: list[PaperPage],
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[dict]:
    """Split pages into chunks carrying conservative section and page metadata."""
    valid_pages = [
        PaperPage(int(page.number), str(page.text or ""))
        for page in pages
        if int(page.number) > 0
    ]
    chunks: list[dict] = []
    for section in _detect_sections(_clean_pages(valid_pages)):
        if section.label in EXCLUDED_SECTION_LABELS:
            continue
        section_text, page_spans = _section_text_and_page_spans(section)
        cursor = 0
        for content in split_text(
            section_text,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        ):
            search_start = max(0, cursor - chunk_overlap)
            start = section_text.find(content, search_start)
            if start < 0:
                start = section_text.find(content)
            if start < 0:
                start = cursor
            end = start + len(content)
            page_start, page_end = _chunk_page_range(start, end, page_spans)
            chunks.append(
                {
                    "content": content,
                    "metadata": {
                        "section_label": section.label,
                        "page_start": page_start,
                        "page_end": page_end,
                    },
                }
            )
            cursor = end
    return chunks


def split_structured_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[dict]:
    """Split optional paper-like text without inventing page metadata."""
    chunks = split_paper_pages(
        [PaperPage(1, text)],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    for chunk in chunks:
        chunk["metadata"]["page_start"] = None
        chunk["metadata"]["page_end"] = None
    return chunks


def detect_section_labels(pages: list[PaperPage]) -> tuple[str, ...]:
    """Return detected canonical labels, including excluded noise sections."""
    labels = {
        section.label
        for section in _detect_sections(_clean_pages(pages))
        if section.label is not None
    }
    return tuple(sorted(labels))


__all__ = [
    "PaperPage",
    "detect_section_labels",
    "split_paper_pages",
    "split_structured_text",
]
