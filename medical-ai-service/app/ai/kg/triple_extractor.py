"""LLM-backed medical knowledge graph triple extraction."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from app.ai.kg.triple_prompts import RELATION_TYPES, TRIPLE_SYSTEM_PROMPT, build_triple_user_prompt
from app.ai.llm import get_llm
from app.ai.ner.medical_ner import MedicalEntity, extract_medical_entities


@dataclass(frozen=True)
class MedicalTriple:
    head: str
    relation: str
    tail: str
    confidence: float
    source_chunk: str
    source: str = "llm_extracted"


async def extract_medical_triples(
    text: str,
    entities: list[MedicalEntity] | None = None,
    llm: Any | None = None,
    source_chunk: str = "",
) -> list[MedicalTriple]:
    """Extract KG triples from medical text."""
    normalized_text = (text or "").strip()
    if not normalized_text:
        return []

    if entities is None:
        entities = await extract_medical_entities(normalized_text)
    if not entities:
        return []

    entity_names = _ordered_entity_names(entities, normalized_text)
    if len(entity_names) < 2:
        return []

    model = llm or get_llm()
    messages = [
        {"role": "system", "content": TRIPLE_SYSTEM_PROMPT},
        {"role": "user", "content": build_triple_user_prompt(normalized_text, entity_names)},
    ]

    try:
        raw_output = await model.achat(messages, temperature=0.0, max_tokens=1500)
    except TypeError:
        raw_output = await model.achat(messages)
    except Exception:
        return []

    raw_triples = _parse_llm_json(raw_output)
    return _validate_triples(raw_triples, entity_names, normalized_text, source_chunk)


def triple_identity(triple: MedicalTriple) -> str:
    """Stable identity for deduping triples outside this module."""
    raw = f"{triple.head}\t{triple.relation}\t{triple.tail}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _ordered_entity_names(entities: list[MedicalEntity], text: str) -> list[str]:
    names: list[str] = []
    for entity in sorted(entities, key=lambda item: (item.start, item.end)):
        if entity.text in text and entity.text not in names:
            names.append(entity.text)
    return names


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


def _validate_triples(
    raw_triples: list[dict[str, Any]],
    entity_names: list[str],
    text: str,
    source_chunk: str,
) -> list[MedicalTriple]:
    allowed_relations = set(RELATION_TYPES)
    allowed_entities = set(entity_names)
    triples: list[MedicalTriple] = []
    seen: set[tuple[str, str, str]] = set()

    for item in raw_triples:
        head = str(item.get("head", "")).strip()
        relation = str(item.get("relation", "")).strip()
        tail = str(item.get("tail", "")).strip()
        if (
            not head
            or not tail
            or head == tail
            or head not in allowed_entities
            or tail not in allowed_entities
            or head not in text
            or tail not in text
            or relation not in allowed_relations
        ):
            continue

        key = (head, relation, tail)
        if key in seen:
            continue
        seen.add(key)

        triples.append(
            MedicalTriple(
                head=head,
                relation=relation,
                tail=tail,
                confidence=_coerce_confidence(item.get("confidence", 0.0)),
                source_chunk=source_chunk,
            )
        )
    return triples


def _coerce_confidence(value: Any) -> float:
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        confidence = 0.0
    return max(0.0, min(1.0, confidence))
