"""Neo4j client for the medical knowledge graph."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.core.config import settings


KG_SCHEMA_STATEMENTS = (
    "CREATE CONSTRAINT medical_entity_id IF NOT EXISTS "
    "FOR (e:MedicalEntity) REQUIRE e.id IS UNIQUE",
    "CREATE INDEX medical_entity_name IF NOT EXISTS "
    "FOR (e:MedicalEntity) ON (e.name)",
    "CREATE INDEX medical_entity_category IF NOT EXISTS "
    "FOR (e:MedicalEntity) ON (e.category)",
    "CREATE CONSTRAINT medical_document_id IF NOT EXISTS "
    "FOR (d:MedicalDocument) REQUIRE d.id IS UNIQUE",
    "CREATE INDEX medical_relation_type IF NOT EXISTS "
    "FOR ()-[r:MEDICAL_RELATION]-() ON (r.type)",
)


class Neo4jClient:
    """Thin wrapper around the official Neo4j driver.

    The driver is imported lazily so ordinary app startup and unit tests do not
    require Neo4j to be installed or reachable until KG functionality is used.
    """

    def __init__(
        self,
        uri: str | None = None,
        username: str | None = None,
        password: str | None = None,
        driver: Any | None = None,
    ) -> None:
        self.uri = uri or settings.NEO4J_URI
        self.username = username or settings.NEO4J_USERNAME
        self.password = password or settings.NEO4J_PASSWORD
        self._driver = driver

    @property
    def driver(self) -> Any:
        if self._driver is None:
            try:
                from neo4j import GraphDatabase
            except ImportError as exc:
                raise RuntimeError(
                    "Neo4j driver is not installed. Install project requirements before using KG features."
                ) from exc
            self._driver = GraphDatabase.driver(self.uri, auth=(self.username, self.password))
        return self._driver

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()

    def verify_connectivity(self) -> None:
        self.driver.verify_connectivity()

    def create_schema(self, statements: Iterable[str] = KG_SCHEMA_STATEMENTS) -> None:
        with self.driver.session() as session:
            for statement in statements:
                session.run(statement)

    def upsert_entity(
        self,
        entity_id: str,
        name: str,
        category: str,
        aliases: list[str] | None = None,
        source: str | None = None,
    ) -> dict[str, Any] | None:
        query = """
        MERGE (e:MedicalEntity {id: $id})
        SET e.name = $name,
            e.category = $category,
            e.aliases = $aliases,
            e.source = $source,
            e.updated_at = datetime()
        RETURN e.id AS id, e.name AS name, e.category AS category
        """
        with self.driver.session() as session:
            result = session.run(
                query,
                id=entity_id,
                name=name,
                category=category,
                aliases=aliases or [],
                source=source,
            )
            record = result.single()
            return dict(record) if record is not None else None

    def create_relation(
        self,
        source_id: str,
        target_id: str,
        relation_type: str,
        confidence: float = 1.0,
        evidence: str | None = None,
        source: str = "manual",
    ) -> None:
        query = """
        MATCH (source:MedicalEntity {id: $source_id})
        MATCH (target:MedicalEntity {id: $target_id})
        MERGE (source)-[r:MEDICAL_RELATION {type: $relation_type}]->(target)
        SET r.confidence = $confidence,
            r.evidence = $evidence,
            r.source = $source,
            r.updated_at = datetime()
        """
        with self.driver.session() as session:
            session.run(
                query,
                source_id=source_id,
                target_id=target_id,
                relation_type=relation_type,
                confidence=max(0.0, min(1.0, float(confidence))),
                evidence=evidence,
                source=source,
            )
