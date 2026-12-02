from __future__ import annotations

from pymilvus import Collection, connections, utility
from sqlalchemy import func

from app.db.models import DocumentChunk
from app.db.session import SessionLocal

LEGACY_COLLECTION_CANDIDATES = (
    "medical_docs_qwen3_v33_final",
    "medical_docs_qwen3_v33",
)


def _count_document_chunks() -> int:
    db = SessionLocal()
    try:
        return int(db.query(func.count(DocumentChunk.id)).scalar() or 0)
    finally:
        db.close()


def _collection_exists(collection_name: str, *, using: str = "default") -> bool:
    return bool(utility.has_collection(collection_name, using=using))


def _collection_num_entities(collection_name: str, *, using: str = "default") -> int:
    return int(Collection(collection_name, using=using).num_entities)


def _legacy_collection_candidates(*, using: str = "default") -> list[dict]:
    return [
        {"collection_name": name, "exists": _collection_exists(name, using=using)}
        for name in LEGACY_COLLECTION_CANDIDATES
    ]


def inspect_collection_alignment(collection_name: str, *, using: str = "default") -> dict:
    document_chunks = _count_document_chunks()
    exists = _collection_exists(collection_name, using=using)
    num_entities = _collection_num_entities(collection_name, using=using) if exists else None
    return {
        "collection_name": collection_name,
        "exists": exists,
        "num_entities": num_entities,
        "document_chunks": document_chunks,
        "aligned": bool(exists and num_entities == document_chunks),
        "legacy_candidates": _legacy_collection_candidates(using=using),
    }


def inspect_default_collection_alignment(
    collection_name: str,
    *,
    alias: str = "vector_store_alignment",
    host: str,
    port: int,
    timeout: float = 2,
) -> dict:
    connections.connect(alias=alias, host=host, port=port, timeout=timeout)
    try:
        return inspect_collection_alignment(collection_name, using=alias)
    finally:
        connections.disconnect(alias)
