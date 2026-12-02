"""Medical knowledge graph subgraph retrieval prototype."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.ai.kg.neo4j_client import Neo4jClient
from app.ai.kg.triple_extractor import MedicalTriple
from app.ai.kg.triple_prompts import RELATION_LABELS
from app.ai.ner.medical_ner import MedicalEntity, extract_medical_entities


@dataclass(frozen=True)
class KGContext:
    entities: list[str]
    triples: list[MedicalTriple]
    formatted_text: str
    source: str
    entity_count: int
    triple_count: int


async def retrieve_kg_context(
    query: str,
    max_hops: int = 2,
    max_entities: int = 10,
    max_nodes: int = 50,
    client: Neo4jClient | Any | None = None,
    entities: list[MedicalEntity] | None = None,
) -> KGContext:
    """Retrieve a small KG context for a medical query."""
    normalized_query = (query or "").strip()
    if not normalized_query:
        return _empty_context()

    if entities is None:
        entities = await extract_medical_entities(normalized_query)
    if not entities:
        return _empty_context()

    entity_names = _entity_names(entities, max_entities)
    if not entity_names:
        return _empty_context()

    kg_client = client or Neo4jClient()
    triples = _query_subgraph(kg_client, entity_names, max_hops=max_hops, max_nodes=max_nodes)
    formatted = format_triples_as_context(triples)
    source = _source_label(triples)
    return KGContext(
        entities=entity_names,
        triples=triples,
        formatted_text=formatted,
        source=source,
        entity_count=len(entity_names),
        triple_count=len(triples),
    )


def format_triples_as_context(triples: list[MedicalTriple]) -> str:
    """Format triples as natural-language context for RAG prompts."""
    if not triples:
        return ""
    lines = ["相关知识图谱信息："]
    for triple in triples:
        relation_label = RELATION_LABELS.get(triple.relation, triple.relation)
        lines.append(f"- {triple.head} {relation_label} {triple.tail}")
    return "\n".join(lines)


def _query_subgraph(
    client: Neo4jClient | Any,
    entity_names: list[str],
    max_hops: int = 2,
    max_nodes: int = 50,
) -> list[MedicalTriple]:
    hops = max(1, min(int(max_hops), 2))
    limit = max(1, min(int(max_nodes), 200))
    cypher = f"""
    MATCH (n:MedicalEntity)
    WHERE n.name IN $entity_names
    MATCH path = (n)-[r:MEDICAL_RELATION*1..{hops}]-(m:MedicalEntity)
    WITH relationships(path) AS rels
    UNWIND rels AS rel
    WITH DISTINCT startNode(rel).name AS head,
                  rel.type AS relation,
                  endNode(rel).name AS tail,
                  rel.confidence AS confidence,
                  rel.source AS source,
                  rel.evidence AS evidence
    RETURN head, relation, tail, confidence, source, evidence
    LIMIT $max_nodes
    """

    with client.driver.session() as session:
        result = session.run(cypher, entity_names=entity_names, max_nodes=limit)
        records = [dict(record) for record in result]

    triples: list[MedicalTriple] = []
    for record in records:
        head = str(record.get("head") or "").strip()
        relation = str(record.get("relation") or "").strip()
        tail = str(record.get("tail") or "").strip()
        if not head or not relation or not tail:
            continue
        triples.append(
            MedicalTriple(
                head=head,
                relation=relation,
                tail=tail,
                confidence=_coerce_confidence(record.get("confidence", 1.0)),
                source_chunk=str(record.get("evidence") or ""),
                source=str(record.get("source") or "unknown"),
            )
        )
    return triples


def _entity_names(entities: list[MedicalEntity], max_entities: int) -> list[str]:
    names: list[str] = []
    for entity in sorted(entities, key=lambda item: (item.start, item.end)):
        if entity.text not in names:
            names.append(entity.text)
        if len(names) >= max_entities:
            break
    return names


def _source_label(triples: list[MedicalTriple]) -> str:
    sources = {triple.source for triple in triples if triple.source}
    if not sources:
        return "none"
    if len(sources) > 1:
        return "both"
    return next(iter(sources))


def _coerce_confidence(value: Any) -> float:
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        confidence = 1.0
    return max(0.0, min(1.0, confidence))


def _empty_context() -> KGContext:
    return KGContext(
        entities=[],
        triples=[],
        formatted_text="",
        source="none",
        entity_count=0,
        triple_count=0,
    )
