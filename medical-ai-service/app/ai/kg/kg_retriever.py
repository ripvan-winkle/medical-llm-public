"""Online knowledge graph retriever for RAG augmentation."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.ai.kg.neo4j_client import Neo4jClient
from app.ai.ner.medical_ner import MedicalEntity, extract_medical_entities
from app.core.config import settings
from app.services.permission_service import (
    ROLE_USER,
    filter_docs_by_permission,
    trim_citation_metadata,
    validate_role,
    validate_team_value,
)

logger = logging.getLogger(__name__)

EntityExtractor = Callable[[str], Awaitable[list[MedicalEntity]]]
ClientFactory = Callable[[], Any]


@dataclass(frozen=True)
class KGEntity:
    name: str
    type: str

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "type": self.type}


@dataclass(frozen=True)
class KGRelation:
    head: str
    rel: str
    tail: str
    source: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, str]:
        return {"head": self.head, "rel": self.rel, "tail": self.tail, "source": self.source}


@dataclass(frozen=True)
class KGRetrieveResult:
    entities: list[dict[str, str]] = field(default_factory=list)
    relations: list[dict[str, str]] = field(default_factory=list)
    kg_used: bool = False
    fallback_reason: str | None = None


class KGRetriever:
    """Permission-aware online KG retriever with fail-closed degradation."""

    def __init__(
        self,
        *,
        entity_extractor: EntityExtractor = extract_medical_entities,
        client_factory: ClientFactory = Neo4jClient,
        max_context_items: int | None = None,
    ) -> None:
        self.entity_extractor = entity_extractor
        self.client_factory = client_factory
        self.max_context_items = max_context_items or settings.RAG_KG_MAX_CONTEXT_ITEMS
        self._client: Any | None = None

    async def retrieve(
        self,
        query: str,
        user_id: int,
        team_value: str,
        role: str = ROLE_USER,
        query_type: str | None = None,
        allowed_query_types: list[str] | None = None,
    ) -> KGRetrieveResult:
        validate_team_value(team_value)
        validate_role(role)
        if query_type is not None:
            effective_allowed = allowed_query_types or settings.RAG_KG_ALLOWED_QUERY_TYPES
            if query_type not in effective_allowed:
                return KGRetrieveResult(kg_used=False, fallback_reason="query_type_skip")

        entities = await self.entity_extractor(query)
        if not entities:
            return KGRetrieveResult(kg_used=False, fallback_reason="no_entity")

        kg_entities = [_entity_to_read(entity) for entity in entities]
        try:
            records = self._query_subgraph(_entity_names(entities))
        except Exception as exc:
            logger.warning("KG retrieval failed, fallback to vector-only RAG: %s", exc)
            return KGRetrieveResult(
                entities=[entity.to_dict() for entity in kg_entities],
                relations=[],
                kg_used=False,
                fallback_reason="neo4j_unavailable",
            )

        relations = _dedupe_relations(
            _record_to_relation(record)
            for record in records
        )
        relations = _filter_relations_by_permission(relations, user_id=user_id, team_value=team_value, role=role)
        relations = relations[: self.max_context_items]
        return KGRetrieveResult(
            entities=[entity.to_dict() for entity in kg_entities],
            relations=[relation.to_dict() for relation in relations],
            kg_used=bool(relations),
            fallback_reason=None if relations else "no_relation",
        )

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = self.client_factory()
        return self._client

    def _query_subgraph(self, entity_names: list[str]) -> list[dict[str, Any]]:
        if not entity_names:
            return []

        cypher = """
        MATCH (n:MedicalEntity)
        WHERE n.name IN $entity_names
        MATCH path = (n)-[r:MEDICAL_RELATION*1..2]-(m:MedicalEntity)
        WITH relationships(path) AS rels
        UNWIND rels AS rel
        WITH DISTINCT startNode(rel).name AS head,
                      rel.type AS relation,
                      endNode(rel).name AS tail,
                      rel.source AS source,
                      rel.evidence AS evidence,
                      coalesce(properties(rel).metadata, {}) AS metadata
        RETURN head, relation, tail, source, evidence, metadata
        LIMIT $max_nodes
        """
        with self.client.driver.session() as session:
            result = session.run(cypher, entity_names=entity_names, max_nodes=self.max_context_items)
            return [dict(record) for record in result]


def _entity_to_read(entity: MedicalEntity) -> KGEntity:
    return KGEntity(name=entity.text, type=entity.category)


def _entity_names(entities: list[MedicalEntity]) -> list[str]:
    names: list[str] = []
    for entity in sorted(entities, key=lambda item: (item.start, item.end)):
        if entity.text not in names:
            names.append(entity.text)
    return names


def _record_to_relation(record: dict[str, Any]) -> KGRelation | None:
    head = str(record.get("head") or "").strip()
    rel = str(record.get("relation") or record.get("rel") or "").strip()
    tail = str(record.get("tail") or "").strip()
    if not head or not rel or not tail:
        return None

    metadata_candidate = record.get("metadata")
    metadata: dict[str, Any] = metadata_candidate if isinstance(metadata_candidate, dict) else {}
    source = _safe_source(str(record.get("source") or metadata.get("filename") or "CMeKG"), metadata)
    return KGRelation(head=head, rel=rel, tail=tail, source=source, metadata=metadata)


def _safe_source(source: str, metadata: dict[str, Any]) -> str:
    if not metadata:
        return source
    safe_metadata = trim_citation_metadata(metadata)
    return str(safe_metadata.get("filename") or safe_metadata.get("document_id") or source)


def _dedupe_relations(relations: Any) -> list[KGRelation]:
    seen: set[tuple[str, str, str]] = set()
    deduped: list[KGRelation] = []
    for relation in relations:
        if relation is None:
            continue
        key = (relation.head, relation.rel, relation.tail)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(relation)
    return deduped


def _filter_relations_by_permission(
    relations: list[KGRelation],
    *,
    user_id: int,
    team_value: str,
    role: str,
) -> list[KGRelation]:
    filtered: list[KGRelation] = []
    for relation in relations:
        if not relation.metadata:
            filtered.append(relation)
            continue
        docs = [{"metadata": relation.metadata}]
        if filter_docs_by_permission(docs, user_id=user_id, team_value=team_value, role=role):
            filtered.append(relation)
    return filtered


kg_retriever = KGRetriever()


__all__ = ["KGEntity", "KGRelation", "KGRetrieveResult", "KGRetriever", "kg_retriever"]
