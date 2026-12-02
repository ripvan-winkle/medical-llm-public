"""Finalize protected answers while keeping model control comments out of live text."""
import re

from app.ai.rag.claim_support import split_claim_support
from app.ai.rag.rag_composer import ensure_answer_layers, sanitize_inline_citations
from app.ai.rag.safety import SafetyLevel, build_medical_safety_notice, check_keyword_safety
from app.services.request_boundary_foundation import BoundaryError

_OPEN = "<!--"


class VisibleAnswerStream:
    def __init__(self):
        self.pending = ""
        self.in_comment = False

    def feed(self, text):
        data = self.pending + text
        self.pending = ""
        visible = []
        while data:
            if self.in_comment:
                end = data.find("-->")
                if end < 0:
                    self.pending = data[-2:]
                    break
                self.in_comment = False
                data = data[end + 3:]
                continue
            start = data.find(_OPEN)
            if start >= 0:
                visible.append(data[:start])
                data = data[start + len(_OPEN):]
                self.in_comment = True
                continue
            keep = 0
            for length in range(min(len(data), len(_OPEN) - 1), 0, -1):
                if data.endswith(_OPEN[:length]):
                    keep = length
                    break
            visible.append(data[:-keep] if keep else data)
            self.pending = data[-keep:] if keep else ""
            break
        return "".join(visible)


def finalize_protected_answer(raw, citations, question):
    answer, claims = split_claim_support(raw, citations)
    # Malformed or incomplete model comments are never user-facing content.
    answer = re.sub(r"<!--.*?(?:-->|\Z)", "", answer, flags=re.DOTALL)
    for length in range(len(_OPEN) - 1, 0, -1):
        if answer.endswith(_OPEN[:length]):
            answer = answer[:-length]
            break
    answer = sanitize_inline_citations(answer, len(citations)).strip()
    if not answer:
        raise BoundaryError("authorization_unavailable")
    notice = build_medical_safety_notice(question)
    if check_keyword_safety(question).level in (SafetyLevel.EMERGENCY, SafetyLevel.DANGEROUS):
        answer = notice + "\n\n" + answer
    else:
        answer += "\n\n" + notice
    return ensure_answer_layers(answer, has_knowledge_base=True), claims
