from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Document, DocumentChunk, ResearchWorkspace, User
from app.services.permission_service import can_view_document

logger = logging.getLogger(__name__)
MAX_LEGACY_CHUNKS = 10000


def verified_scoped_hits(db: Session, user_id: int, collection: str, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    user = db.get(User, user_id)
    workspace = db.query(ResearchWorkspace).filter_by(collection=collection, status="active").one_or_none()
    if user is None or workspace is None or workspace.owner_user_id != user.id:
        return []
    ids = [str(item.get("id")) for item in hits if item.get("id")]
    if not ids:
        return []
    rows = (db.query(Document, DocumentChunk).join(DocumentChunk, DocumentChunk.document_id == Document.id)
            .filter(Document.collection == collection, Document.status.in_(["indexed", "ready"]), Document.evidence_mutating.is_(False),
                    DocumentChunk.vector_id.in_(ids)).all())
    verified = {}
    for document, chunk in rows:
        if document.owner_user_id != user.id or not can_view_document(user, document):
            continue
        identity = {"document_id": document.id, "chunk_index": chunk.chunk_index,
                    "owner_user_id": document.owner_user_id, "team_value": document.team_value,
                    "visibility": document.visibility, "collection": document.collection}
        if all((chunk.meta or {}).get(k) == v for k, v in identity.items()):
            verified[chunk.vector_id] = (identity, chunk.content)
    result = []
    for hit in hits:
        expected = verified.get(str(hit.get("id")))
        if expected is None:
            continue
        identity, content = expected
        if hit.get("content") == content and all((hit.get("metadata") or {}).get(k) == v for k, v in identity.items()):
            result.append(hit)
    return result


def verified_legacy_documents(db: Session, user_id: int, collection: str, store_factory: Any) -> list[dict[str, Any]]:
    user = db.get(User, user_id)
    workspace = db.query(ResearchWorkspace).filter_by(collection=collection, status="active").one_or_none()
    if user is None or workspace is None or workspace.owner_user_id != user.id:
        return []
    rows = (db.query(Document, DocumentChunk).join(DocumentChunk, DocumentChunk.document_id == Document.id)
            .filter(Document.collection == collection, Document.status.in_(["indexed", "ready"]), Document.evidence_mutating.is_(False))
            .limit(MAX_LEGACY_CHUNKS + 1).all())
    if len(rows) > MAX_LEGACY_CHUNKS:
        raise RuntimeError("Legacy scope exceeds verified retrieval limit")
    expected: dict[str, tuple[dict[str, Any], str]] = {}
    for document, chunk in rows:
        if not can_view_document(user, document) or document.owner_user_id != user.id or not chunk.vector_id:
            continue
        identity = {"document_id": document.id, "chunk_index": chunk.chunk_index,
                    "owner_user_id": document.owner_user_id, "team_value": document.team_value,
                    "visibility": document.visibility, "collection": document.collection}
        metadata = chunk.meta or {}
        if any(metadata.get(key) != value for key, value in identity.items()):
            logger.warning("Legacy chunk identity is incomplete; chunk withheld")
            continue
        if chunk.vector_id in expected:
            raise RuntimeError("Duplicate legacy vector identity")
        expected[chunk.vector_id] = (identity, chunk.content)
    if not expected:
        return []
    store = store_factory()
    verified: list[dict[str, Any]] = []
    ids = list(expected)
    for offset in range(0, len(ids), 500):
        for row in store.get_documents_by_ids(ids[offset:offset + 500]):
            identity_and_content = expected.get(str(row.get("id")))
            if identity_and_content is None:
                continue
            identity, content = identity_and_content
            metadata = row.get("metadata") or {}
            if row.get("content") == content and all(metadata.get(key) == value for key, value in identity.items()):
                verified.append(row)
            else:
                logger.warning("Legacy vector identity mismatch; vector withheld")
    return verified
