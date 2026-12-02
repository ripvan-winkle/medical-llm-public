from __future__ import annotations

from typing import Any, cast

from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import QueryableAttribute, Session, defer, load_only

from app.common.workspace_keys import ACADEMIC_TEACHING_COLLECTION
from app.core.config import settings
from app.services.workspace_access import academic_teaching_member, shared_workspace_clause, teaching_document_clause
from app.db.models import Document, DocumentChunk, ResearchWorkspace, User
from app.services.permission_service import VISIBILITY_TEAM, validate_visibility


class DocumentRepository:
    """Persist Document ORM state while keeping cross-system compensation in services.

    Document flows are different from ordinary CRUD: visibility updates, reindexing, and deletion
    must coordinate SQLAlchemy state with Milvus vectors and hybrid index rebuilds. For that reason
    commit / rollback / refresh stay exposed here and are intentionally orchestrated by the service
    layer, where the external side effects and compensation logic live.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def create_document(self, document: Document) -> Document:
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)
        return document

    def create_chunks(self, chunks: list[DocumentChunk]) -> list[DocumentChunk]:
        self.db.add_all(chunks)
        return chunks

    def get_document(self, document_id: int) -> Document | None:
        return self.db.get(Document, document_id)

    def list_documents_by_ids(self, document_ids: list[int]) -> list[Document]:
        if not document_ids:
            return []
        return (
            self.db.query(Document)
            .filter(Document.id.in_(document_ids))
            .all()
        )

    def list_user_documents(self, user_id: int) -> list[Document]:
        return (
            self.db.query(Document)
            .filter(Document.user_id == user_id)
            .order_by(Document.created_at.desc())
            .all()
        )

    def list_visible_documents(
        self,
        user: User,
        visibility_filter: str | None = None,
        scope: str | None = None,
        collection: str | None = None,
        cursor: tuple[datetime, int] | None = None,
        limit: int | None = None,
    ) -> list[Document]:
        query = self.db.query(Document).options(
            defer(cast(QueryableAttribute[Any], Document.meta)),
            load_only(
                Document.id, Document.user_id, Document.owner_user_id, Document.visibility,
                Document.team_value, Document.collection, Document.filename, Document.source_type,
                Document.status, Document.chunk_count, Document.created_at,
            ),
        ).filter(
            or_(
                Document.owner_user_id == user.id,
                and_(
                    Document.visibility == VISIBILITY_TEAM,
                    Document.team_value == user.team_value,
                    Document.collection.in_(select(ResearchWorkspace.collection).where(
                        shared_workspace_clause(user),
                        ResearchWorkspace.status == "active",
                        ResearchWorkspace.deleted_at.is_(None),
                    )),
                ),
            )
        )
        teaching_filter = or_(Document.collection.is_(None), Document.collection != ACADEMIC_TEACHING_COLLECTION)
        if settings.ACADEMIC_TEACHING_SCOPE_ENABLED and academic_teaching_member(user):
            teaching_collections = select(ResearchWorkspace.collection).where(
                shared_workspace_clause(user), ResearchWorkspace.status == "active", ResearchWorkspace.deleted_at.is_(None),
            )
            teaching_filter = or_(teaching_filter,
                                  and_(Document.collection.in_(teaching_collections), teaching_document_clause()))
        query = query.filter(teaching_filter)
        if getattr(user, "is_guest", False):
            from app.services.guest_access_service import sample_workspace
            query = query.filter(Document.collection == sample_workspace(self.db).collection)
        if visibility_filter:
            query = query.filter(Document.visibility == validate_visibility(visibility_filter))
        if scope == "mine":
            query = query.filter(Document.owner_user_id == user.id)
        elif scope == "team":
            query = query.filter(Document.visibility == VISIBILITY_TEAM, Document.team_value == user.team_value)
        elif scope is not None:
            raise ValueError("Invalid scope")
        if collection is not None:
            query = query.filter(Document.collection == collection)
        if cursor is not None:
            created_at, document_id = cursor
            query = query.filter(
                or_(Document.created_at < created_at, and_(Document.created_at == created_at, Document.id < document_id))
            )
        query = query.order_by(Document.created_at.desc(), Document.id.desc())
        return query.limit(limit).all() if limit is not None else query.all()

    def delete_chunks(self, chunks: list[DocumentChunk]) -> None:
        for chunk in chunks:
            self.db.delete(chunk)

    def delete_document(self, document: Document) -> None:
        self.db.delete(document)

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()

    def refresh(self, instance: Any) -> None:
        self.db.refresh(instance)

    def flush(self) -> None:
        self.db.flush()
