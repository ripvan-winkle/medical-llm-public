from __future__ import annotations

import json
import re
from typing import Any


CLAIM_SUPPORT_MARKER = "<!--CLAIM_SUPPORT:"
_MARKER_PATTERN = re.compile(r"\s*<!--CLAIM_SUPPORT:(\{.*?\})-->\s*", re.DOTALL)
_SUPPORT_VALUES = {"direct", "partial", "unsupported", "unknown"}


def split_claim_support(answer: str, citations: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Keep only model-emitted, auditable bindings; invalid data becomes unknown."""
    match = _MARKER_PATTERN.search(answer)
    clean_answer = _MARKER_PATTERN.sub("", answer).strip()
    if not match:
        return clean_answer, []
    try:
        payload = json.loads(match.group(1))
        items = payload.get("claim_support") if isinstance(payload, dict) else None
    except json.JSONDecodeError:
        return clean_answer, []
    if not isinstance(items, list):
        return clean_answer, []

    seen_ids: set[str] = set()
    bindings: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        claim_id = item.get("claim_id")
        text = item.get("text")
        indexes = item.get("citation_indexes")
        support = item.get("support")
        valid = (
            isinstance(claim_id, str) and bool(claim_id.strip()) and claim_id not in seen_ids
            and isinstance(text, str) and bool(text.strip()) and text in clean_answer
            and isinstance(indexes, list) and indexes
            and all(type(index) is int and 0 <= index < len(citations) for index in indexes)
            and len(set(indexes)) == len(indexes)
            and support in _SUPPORT_VALUES
        )
        if not isinstance(claim_id, str) or not claim_id.strip() or claim_id in seen_ids:
            continue
        seen_ids.add(claim_id)
        if not valid:
            bindings.append({"claim_id": claim_id, "text": text if isinstance(text, str) and text in clean_answer else "", "citation_indexes": [], "support": "unknown"})
        else:
            bindings.append({"claim_id": claim_id, "text": text, "citation_indexes": indexes, "support": support})
    return clean_answer, bindings
