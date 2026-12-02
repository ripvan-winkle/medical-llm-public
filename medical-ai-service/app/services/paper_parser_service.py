from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from urllib.error import URLError
from urllib.request import Request, urlopen
from defusedxml import ElementTree  # type: ignore[import-untyped]

from pypdf import PdfReader

from app.core.config import settings
from app.services.paper_structure_service import PaperPage

_SECTION_NAMES = {"abstract", "introduction", "methods", "results", "discussion"}
_NUMBERED_HEADING = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][A-Za-z0-9 ,:;()'/-]{2,159}$")
_TITLE_CASE_HEADING = re.compile(r"^[A-Z][A-Za-z-]*(?:\s+(?:and|of|the|for|in|to|discussion|scope|future|materials|methods|[A-Z][A-Za-z-]*)){1,10}$")
_SINGLE_WORD_HEADINGS = {"methodology", "conclusion", "references"}


@dataclass(frozen=True)
class ParsedPaper:
    parser_name: str
    text: str
    sections: list[dict[str, object]]
    tables: list[dict[str, object]]
    page_count: int


def parse_paper(pdf_path: Path) -> ParsedPaper:
    if settings.PAPER_GROBID_BASE_URL:
        try:
            return _parse_with_grobid(pdf_path)
        except (OSError, URLError, ValueError, ElementTree.ParseError):
            pass
    return _parse_text_layer(pdf_path)


def _parse_with_grobid(pdf_path: Path) -> ParsedPaper:
    boundary = "----MedicalPaperBoundary"
    content = pdf_path.read_bytes()
    body = b"".join((
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="input"; filename="{pdf_path.name}"\r\n'.encode(),
        b"Content-Type: application/pdf\r\n\r\n",
        content,
        f"\r\n--{boundary}--\r\n".encode(),
    ))
    request = Request(
        f"{settings.PAPER_GROBID_BASE_URL}/api/processFulltextDocument",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urlopen(request, timeout=settings.PAPER_PARSE_TIMEOUT_SECONDS) as response:  # noqa: S310 - configured URL is an operator-controlled service endpoint.
        root = ElementTree.fromstring(response.read())
    namespace = {"tei": "http://www.tei-c.org/ns/1.0"}
    sections: list[dict[str, object]] = []
    for division in root.findall(".//tei:body//tei:div", namespace):
        heading = " ".join(division.findtext("tei:head", default="", namespaces=namespace).split())
        text = " ".join(" ".join(division.itertext()).split())
        if not text:
            continue
        sections.append({"title": heading or "正文", "key": heading.casefold(), "page_start": None, "page_end": None, "text": text})
    if not sections:
        raise ValueError("GROBID did not return paper body text")
    tables: list[dict[str, object]] = [{"text": " ".join(" ".join(table.itertext()).split())} for table in root.findall(".//tei:table", namespace)]
    return ParsedPaper("grobid", "\n\n".join(str(item["text"]) for item in sections), sections, tables, 0)


def _parse_text_layer(pdf_path: Path) -> ParsedPaper:
    reader = PdfReader(str(pdf_path))
    pages = [PaperPage(number=index, text=page.extract_text() or "") for index, page in enumerate(reader.pages, start=1)]
    if not any(page.text.strip() for page in pages):
        raise ValueError("PDF has no usable text layer")
    sections = _sections_from_pages(pages)
    return ParsedPaper("pypdf", "\n\n".join(str(item["text"]) for item in sections), sections, [], len(pages))


def _sections_from_pages(pages: list[PaperPage]) -> list[dict[str, object]]:
    sections: list[dict[str, object]] = []
    current_title = "正文"
    current_key = "body"
    current_page = pages[0].number
    lines: list[str] = []
    for page in pages:
        for raw_line in page.text.splitlines():
            line = raw_line.strip()
            key = line.rstrip(":.").casefold()
            if key in _SECTION_NAMES or key in _SINGLE_WORD_HEADINGS or _NUMBERED_HEADING.match(line) or _TITLE_CASE_HEADING.match(line):
                if lines:
                    sections.append({"title": current_title, "key": current_key, "page_start": current_page, "page_end": page.number, "text": "\n".join(lines)})
                current_title, current_key, current_page, lines = line, key if key in _SECTION_NAMES else line.casefold(), page.number, []
            elif line:
                lines.append(line)
    if lines:
        sections.append({"title": current_title, "key": current_key, "page_start": current_page, "page_end": pages[-1].number, "text": "\n".join(lines)})
    return sections
