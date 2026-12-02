"""LLM-backed medical named entity recognition."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from app.ai.llm import get_llm
from app.ai.ner.ner_prompts import NER_SYSTEM_PROMPT, build_ner_user_prompt


ENTITY_TYPES = (
    "DISEASE",
    "SYMPTOM",
    "DRUG",
    "EXAMINATION",
    "BODY_PART",
    "TREATMENT",
    "DEPARTMENT",
)

_CACHE_MAX_SIZE = 1000
_NER_CACHE: OrderedDict[str, list["MedicalEntity"]] = OrderedDict()


@dataclass(frozen=True)
class MedicalEntity:
    """A medical entity extracted from a contiguous span of source text."""

    text: str
    category: str
    start: int
    end: int
    confidence: float


def clear_ner_cache() -> None:
    """Clear the in-memory NER cache for tests or controlled refreshes."""
    _NER_CACHE.clear()


async def extract_medical_entities(
    text: str,
    entity_types: list[str] | tuple[str, ...] | None = None,
    llm: Any | None = None,
) -> list[MedicalEntity]:
    """Extract medical entities from text with LLM few-shot prompting."""
    normalized_text = (text or "").strip()
    if not normalized_text:
        return []

    target_types = _normalize_entity_types(entity_types)
    if not target_types:
        return []

    cache_key = _cache_key(normalized_text, target_types)
    if cache_key in _NER_CACHE:
        _NER_CACHE.move_to_end(cache_key)
        return copy.deepcopy(_NER_CACHE[cache_key])

    model = llm or get_llm()
    messages = [
        {"role": "system", "content": NER_SYSTEM_PROMPT},
        {"role": "user", "content": build_ner_user_prompt(normalized_text, list(target_types))},
    ]

    try:
        raw_output = await model.achat(messages, temperature=0.0, max_tokens=1200)
    except TypeError:
        raw_output = await model.achat(messages)
    except Exception:
        return []

    parsed = _parse_llm_json(raw_output)
    entities = _validate_entities(parsed, normalized_text, set(target_types))
    entities = _dedupe_overlaps(entities)
    _set_cache(cache_key, entities)
    return copy.deepcopy(entities)


def _normalize_entity_types(entity_types: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    allowed = set(ENTITY_TYPES)
    if entity_types is None:
        return ENTITY_TYPES
    normalized: list[str] = []
    for item in entity_types:
        value = str(item).strip().upper()
        if value in allowed and value not in normalized:
            normalized.append(value)
    return tuple(normalized)


def _cache_key(text: str, entity_types: tuple[str, ...]) -> str:
    payload = f"{text}\n{'|'.join(entity_types)}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _set_cache(cache_key: str, entities: list[MedicalEntity]) -> None:
    _NER_CACHE[cache_key] = copy.deepcopy(entities)
    _NER_CACHE.move_to_end(cache_key)
    while len(_NER_CACHE) > _CACHE_MAX_SIZE:
        _NER_CACHE.popitem(last=False)


def _parse_llm_json(raw_output: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_output, str):
        return []

    candidates = [raw_output.strip()]
    fenced_match = re.search(r"```(?:json)?\s*(.*?)```", raw_output, flags=re.IGNORECASE | re.DOTALL)
    if fenced_match:
        candidates.insert(0, fenced_match.group(1).strip())

    bracket_start = raw_output.find("[")
    bracket_end = raw_output.rfind("]")
    if 0 <= bracket_start < bracket_end:
        candidates.append(raw_output[bracket_start : bracket_end + 1])

    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
    return []


def _validate_entities(
    raw_entities: list[dict[str, Any]],
    source_text: str,
    target_types: set[str],
) -> list[MedicalEntity]:
    entities: list[MedicalEntity] = []
    search_from = 0

    for item in raw_entities:
        entity_text = str(item.get("text", "")).strip()
        category = str(item.get("category", "")).strip().upper()
        if not entity_text or category not in target_types:
            continue

        start, end = _resolve_span(source_text, entity_text, item.get("start"), item.get("end"), search_from)
        if start is None or end is None:
            continue

        confidence = _coerce_confidence(item.get("confidence", 0.0))
        entities.append(
            MedicalEntity(
                text=source_text[start:end],
                category=category,
                start=start,
                end=end,
                confidence=confidence,
            )
        )
        search_from = end

    return entities


def _resolve_span(
    source_text: str,
    entity_text: str,
    raw_start: Any,
    raw_end: Any,
    search_from: int,
) -> tuple[int | None, int | None]:
    try:
        start = int(raw_start)
        end = int(raw_end)
    except (TypeError, ValueError):
        start = -1
        end = -1

    if 0 <= start < end <= len(source_text) and source_text[start:end] == entity_text:
        return start, end

    found = source_text.find(entity_text, search_from)
    if found == -1:
        found = source_text.find(entity_text)
    if found == -1:
        return None, None
    return found, found + len(entity_text)


def _coerce_confidence(value: Any) -> float:
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        confidence = 0.0
    return max(0.0, min(1.0, confidence))


def _dedupe_overlaps(entities: list[MedicalEntity]) -> list[MedicalEntity]:
    sorted_entities = sorted(
        entities,
        key=lambda entity: (
            entity.start,
            -(entity.end - entity.start),
            -entity.confidence,
        ),
    )
    selected: list[MedicalEntity] = []

    for entity in sorted_entities:
        overlap_index = next(
            (
                index
                for index, existing in enumerate(selected)
                if entity.start < existing.end and existing.start < entity.end
            ),
            None,
        )
        if overlap_index is None:
            selected.append(entity)
            continue

        existing = selected[overlap_index]
        if _is_better_entity(entity, existing):
            selected[overlap_index] = entity

    return sorted(selected, key=lambda entity: (entity.start, entity.end))


def _is_better_entity(candidate: MedicalEntity, existing: MedicalEntity) -> bool:
    candidate_len = candidate.end - candidate.start
    existing_len = existing.end - existing.start
    if candidate_len != existing_len:
        return candidate_len > existing_len
    return candidate.confidence > existing.confidence
