from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.workspace_access import can_access_workspace, permitted_teaching_document
from app.db.models import Document, DocumentChunk, ResearchWorkspace, User
from app.services.permission_service import filter_docs_by_permission


def verified_collection_hits(db: Session, user_id: int, collection: str | None, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not collection or not hits:
        return []
    user = db.query(User).filter_by(id=user_id, is_active=True).one_or_none()
    if user is None:
        return []
    if user.is_guest:
        from app.services.guest_access_service import check_guest_expiry
        check_guest_expiry(user)
    workspaces = db.query(ResearchWorkspace).filter_by(collection=collection, status='active', deleted_at=None).all()
    permitted = any(
        can_access_workspace(user, workspace) and (not user.is_guest or workspace.key == settings.GUEST_SAMPLE_WORKSPACE_KEY)
        for workspace in workspaces
    )
    if not permitted:
        return []
    ids = [str(hit['id']) for hit in hits if isinstance(hit.get('id'), str) and hit['id']]
    if not ids:
        return []
    rows = (db.query(Document, DocumentChunk).join(DocumentChunk, DocumentChunk.document_id == Document.id)
            .filter(Document.collection == collection, Document.status.in_(['indexed', 'ready']),
                    Document.evidence_mutating.is_(False), DocumentChunk.vector_id.in_(ids)).all())
    known: dict[str, tuple[dict[str, Any], str] | None] = {}
    for document, chunk in rows:
        if not permitted_teaching_document(db, user, document):
            continue
        identity = {'document_id': document.id, 'chunk_index': chunk.chunk_index,
                    'owner_user_id': document.owner_user_id, 'team_value': document.team_value,
                    'visibility': document.visibility, 'collection': document.collection}
        role = 'guest' if user.is_guest else user.role
        if not filter_docs_by_permission([{'metadata': identity}], user.id, user.team_value, role):
            continue
        if chunk.vector_id in known:
            known[chunk.vector_id] = None
        else:
            known[chunk.vector_id] = (identity, chunk.content)
    result = []
    for hit in hits:
        hit_id = hit.get('id')
        match = known.get(hit_id) if isinstance(hit_id, str) else None
        metadata = hit.get('metadata')
        if match is None or not isinstance(metadata, dict):
            continue
        identity, content = match
        if hit.get('content') == content and all(metadata.get(key) == value for key, value in identity.items()):
            result.append(hit)
    return result
