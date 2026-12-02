import base64
import logging
import re
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai.rag.rag_service import rag_service
from app.common.workspace_keys import ACADEMIC_TEACHING_COLLECTION
from app.services.workspace_access import permitted_teaching_document, shared_workspace_clause
from app.ai.rag.hybrid_search import rebuild_hybrid_index
from app.db.models import Document, DocumentChunk, EvidenceAdmission, ResearchWorkspace
from app.repositories import DocumentRepository
from app.services.permission_service import (
    VISIBILITY_PRIVATE,
    can_delete_document,
    can_manage_document,
    can_view_document,
    validate_visibility,
)
from app.services.legacy_executor_gate import LegacyProof, locally_valid_legacy_proof

logger = logging.getLogger(__name__)


def _begin_evidence_mutation(db: Session, document_id: int, *, require_ready: bool = False,
                             legacy_proof: LegacyProof | None = None) -> Document:
    document = db.query(Document).filter_by(id=document_id).with_for_update().populate_existing().one_or_none()
    if document is None:
        raise ValueError("Document not found")
    if document.evidence_mutating:
        raise DocumentDeleteError("Document mutation is active or unconfirmed")
    old_record = db.query(EvidenceAdmission.id).filter_by(document_id=document_id).with_for_update().first()
    if old_record is not None:
        if not locally_valid_legacy_proof(legacy_proof):
            raise EvidenceInUseError("Document is in use by an active or unconfirmed model call")
        try:
            if db.get_bind().dialect.name != "mysql":
                raise ValueError("unsupported database")
            server_uuid, database = db.execute(text("SELECT @@server_uuid, DATABASE()")).one()
            if (legacy_proof is None or legacy_proof.expected.database_identity != f"{server_uuid}/{database}"
                or not locally_valid_legacy_proof(legacy_proof)):
                raise ValueError("database mismatch")
        except Exception:
            raise EvidenceInUseError("Legacy control-plane database mismatch") from None
    if document.status == 'processing' or (require_ready and document.status not in {'indexed', 'ready'}):
        raise DocumentDeleteError("Document is not ready for mutation")
    document.evidence_mutating = True
    document.authorization_revision += 1
    db.commit()
    return document


def _finish_evidence_mutation(db: Session, document_id: int) -> None:
    document = db.query(Document).filter_by(id=document_id).with_for_update().populate_existing().one_or_none()
    if document is not None:
        document.evidence_mutating = False
        document.authorization_revision += 1
        db.commit()


def _existing_document_store(document: Document, override=None):
    if override is not None:
        return override
    current = rag_service.vector_store_for(document.collection)
    if not document.collection or not re.fullmatch(r"workspace-[0-9]+", document.collection):
        return current
    chunks = list(document.chunks)
    if not chunks:
        return current
    ids = [chunk.vector_id for chunk in chunks if chunk.vector_id]
    if len(ids) != len(chunks) or len(set(ids)) != len(ids):
        raise DocumentDeleteError("Document vector identity is incomplete")
    legacy = rag_service.vector_store
    current_rows = current.get_documents_by_ids(ids)
    legacy_rows = legacy.get_documents_by_ids(ids)
    def valid(rows):
        by_id = {str(row.get("id")): row for row in rows}
        if set(by_id) != set(ids):
            return False
        for chunk in chunks:
            row = by_id[chunk.vector_id]
            expected = {"document_id": document.id, "chunk_index": chunk.chunk_index,
                        "owner_user_id": document.owner_user_id, "team_value": document.team_value,
                        "visibility": document.visibility, "collection": document.collection}
            if (row.get("content") != chunk.content or any((row.get("metadata") or {}).get(k) != v for k, v in expected.items())
                    or any((chunk.meta or {}).get(k) != v for k, v in expected.items())):
                return False
        return True
    if valid(current_rows) and not legacy_rows:
        return current
    if valid(legacy_rows) and not current_rows:
        return legacy
    raise DocumentDeleteError("Document vectors are missing, duplicated, or cannot be verified")


def _index_document_chunks(
    db: Session,
    document: Document,
    chunks: list[dict],
    source_type: str,
    filename: str | None,
    vector_store=None,
) -> tuple[Document, list[DocumentChunk]]:
    repository = DocumentRepository(db)
    vector_docs: list[dict[str, Any]] = [
        {
            "content": chunk["content"],
            "metadata": {
                **(chunk.get("metadata") or {}),
                "document_id": document.id,
                "chunk_index": index,
                "filename": filename,
                "source_type": source_type,
                "user_id": document.user_id,
                "owner_user_id": document.owner_user_id,
                "team_value": document.team_value,
                "visibility": document.visibility,
                "collection": document.collection,
            },
        }
        for index, chunk in enumerate(chunks)
    ]
    vector_ids: list[str] = []
    store = None
    try:
        store = vector_store or rag_service.vector_store_for(document.collection)
        vector_ids = store.add_documents(vector_docs)
        if len(vector_ids) != len(vector_docs):
            raise RuntimeError("Incomplete document indexing")
        for index, vector_id in enumerate(vector_ids):
            vector_docs[index]["metadata"]["vector_id"] = vector_id

        chunk_rows = [
            DocumentChunk(
                document_id=document.id,
                chunk_index=index,
                content=chunk["content"],
                vector_id=vector_ids[index],
                meta=vector_docs[index]["metadata"],
            )
            for index, chunk in enumerate(chunks)
        ]
        repository.create_chunks(chunk_rows)
        rebuild_hybrid_index()
        document.status = "indexed"
        repository.commit()
    except Exception:
        repository.rollback()
        if vector_ids and store is not None:
            try:
                store.delete_by_ids(vector_ids)
            except Exception:
                logger.exception("Failed to compensate document %s vectors", document.id)
        document.status = "failed"
        repository.commit()
        raise
    repository.refresh(document)
    for chunk_row in chunk_rows:
        repository.refresh(chunk_row)
    return document, chunk_rows


def create_indexed_document(
    db: Session,
    user_id: int,
    team_value: str,
    chunks: list[str],
    source_type: str,
    filename: str | None = None,
    metadata: dict | None = None,
    visibility: str = VISIBILITY_PRIVATE,
    collection: str | None = None,
    vector_store=None,
) -> tuple[Document, list[DocumentChunk]]:
    if not chunks:
        raise ValueError("Document content is empty")

    repository = DocumentRepository(db)
    visibility = validate_visibility(visibility)
    document = Document(
        user_id=user_id,
        owner_user_id=user_id,
        team_value=team_value,
        visibility=visibility,
        collection=collection,
        filename=filename,
        source_type=source_type,
        status="processing",
        chunk_count=len(chunks),
        meta=metadata or {},
    )
    repository.create_document(document)

    chunk_payloads = [
        {"content": chunk, "metadata": metadata or {}}
        for chunk in chunks
    ]
    return _index_document_chunks(db, document, chunk_payloads, source_type, filename, vector_store)


def create_indexed_document_from_chunks(
    db: Session,
    user_id: int,
    team_value: str,
    chunks: list[dict],
    source_type: str,
    filename: str | None = None,
    metadata: dict | None = None,
    visibility: str = VISIBILITY_PRIVATE,
    collection: str | None = None,
    vector_store=None,
) -> tuple[Document, list[DocumentChunk]]:
    if not chunks:
        raise ValueError("Document content is empty")

    normalized_chunks = [
        {
            "content": str(chunk.get("content") or "").strip(),
            "metadata": chunk.get("metadata") or {},
        }
        for chunk in chunks
        if str(chunk.get("content") or "").strip()
    ]
    if not normalized_chunks:
        raise ValueError("Document content is empty")

    repository = DocumentRepository(db)
    visibility = validate_visibility(visibility)
    document = Document(
        user_id=user_id,
        owner_user_id=user_id,
        team_value=team_value,
        visibility=visibility,
        collection=collection,
        filename=filename,
        source_type=source_type,
        status="processing",
        chunk_count=len(normalized_chunks),
        meta=metadata or {},
    )
    repository.create_document(document)
    return _index_document_chunks(db, document, normalized_chunks, source_type, filename, vector_store)


def replace_document_chunks(
    db: Session,
    document_id: int,
    chunks: list[str],
    vector_store=None,
    rebuild_index: bool = True,
) -> tuple[Document, list[DocumentChunk]]:
    """Replace an indexed document's chunks while preserving its access scope."""
    repository = DocumentRepository(db)
    normalized_chunks = [str(chunk).strip() for chunk in chunks if str(chunk).strip()]
    if not normalized_chunks:
        raise ValueError("Document content is empty")

    document = repository.get_document(document_id)
    if document is None:
        raise ValueError(f"Document {document_id} not found")

    document = _begin_evidence_mutation(db, document_id, require_ready=True)
    store = _existing_document_store(document, vector_store)
    old_vector_ids = [chunk.vector_id for chunk in document.chunks if chunk.vector_id]
    vector_docs: list[dict[str, Any]] = [
        {
            "content": content,
            "metadata": {
                **(document.meta or {}),
                "document_id": document.id,
                "chunk_index": index,
                "filename": document.filename,
                "source_type": document.source_type,
                "user_id": document.user_id,
                "owner_user_id": document.owner_user_id,
                "team_value": document.team_value,
                "visibility": document.visibility,
                "collection": document.collection,
            },
        }
        for index, content in enumerate(normalized_chunks)
    ]
    new_vector_ids = store.add_documents(vector_docs)
    if len(new_vector_ids) != len(vector_docs):
        if new_vector_ids:
            store.delete_by_ids(new_vector_ids)
        raise RuntimeError(
            f"Indexed {len(new_vector_ids)} of {len(vector_docs)} replacement chunks"
        )

    try:
        repository.delete_chunks(list(document.chunks))
        repository.flush()
        chunk_rows = [
            DocumentChunk(
                document_id=document.id,
                chunk_index=index,
                content=content,
                vector_id=new_vector_ids[index],
                meta={
                    **(vector_docs[index]["metadata"] if isinstance(vector_docs[index]["metadata"], dict) else {}),
                    "vector_id": new_vector_ids[index],
                },
            )
            for index, content in enumerate(normalized_chunks)
        ]
        repository.create_chunks(chunk_rows)
        document.chunk_count = len(chunk_rows)
        document.status = "indexed"
        repository.commit()
    except Exception:
        repository.rollback()
        try:
            store.delete_by_ids(new_vector_ids)
        except Exception:
            logger.exception(
                "Failed to remove replacement vectors after document %s reindex failure",
                document_id,
            )
        raise

    if old_vector_ids:
        store.delete_by_ids(old_vector_ids)
    if rebuild_index:
        rebuild_hybrid_index(store.get_all_documents())
    _finish_evidence_mutation(db, document_id)
    repository.refresh(document)
    for chunk_row in chunk_rows:
        repository.refresh(chunk_row)
    return document, chunk_rows


def list_user_documents(db: Session, user_id: int) -> list[Document]:
    repository = DocumentRepository(db)
    return repository.list_user_documents(user_id)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")


def list_visible_documents(
    db: Session,
    user,
    visibility_filter: str | None = None,
    scope: str | None = None,
    collection: str | None = None,
) -> list[Document]:
    repository = DocumentRepository(db)
    return repository.list_visible_documents(
        user,
        visibility_filter=visibility_filter,
        scope=scope,
        collection=collection,
    )


def encode_document_cursor(document: Document) -> str:
    raw = f"{document.created_at.isoformat()}|{document.id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_document_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        created_at_raw, document_id_raw = base64.urlsafe_b64decode(padded).decode().rsplit("|", 1)
        return datetime.fromisoformat(created_at_raw), int(document_id_raw)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Invalid cursor") from exc


def list_visible_documents_page(
    db: Session, user, *, visibility_filter: str | None = None, scope: str | None = None,
    collection: str | None = None, cursor: str | None = None, limit: int = 25,
) -> tuple[list[Document], str | None, bool]:
    parsed_cursor = decode_document_cursor(cursor) if cursor else None
    documents = DocumentRepository(db).list_visible_documents(
        user, visibility_filter=visibility_filter, scope=scope, collection=collection,
        cursor=parsed_cursor, limit=limit + 1,
    )
    has_more = len(documents) > limit
    items = documents[:limit]
    return items, encode_document_cursor(items[-1]) if has_more and items else None, has_more


def get_visible_document(db: Session, user, document_id: int) -> Document:
    repository = DocumentRepository(db)
    document = repository.get_document(document_id)
    if document is None or not can_view_document(user, document) or not _can_access_scope(db, user, document, read_teaching=True):
        raise _not_found()
    if document.evidence_mutating:
        raise HTTPException(status_code=409, detail="Document mutation is active or unconfirmed")
    if getattr(user, "is_guest", False):
        from app.services.guest_access_service import sample_workspace, guest_error
        if document.collection != sample_workspace(db).collection:
            raise guest_error("GUEST_FORBIDDEN", "游客仅可读取示例知识库。")
    preview = "".join(chunk.content for chunk in sorted(document.chunks, key=lambda item: item.chunk_index))
    document.content_preview = preview[:500] if preview else None
    return document


def get_manageable_document(db: Session, user, document_id: int) -> Document:
    repository = DocumentRepository(db)
    document = repository.get_document(document_id)
    if document is None or not can_manage_document(user, document) or not _can_access_scope(db, user, document):
        raise _not_found()
    return document


def get_deletable_document(db: Session, user, document_id: int) -> Document:
    repository = DocumentRepository(db)
    document = repository.get_document(document_id)
    if document is None:
        raise _not_found()
    if not can_delete_document(user, document) or not _can_access_scope(db, user, document):
        raise PermissionError("Document delete is only allowed for the owner or super admin")
    return document


def _can_access_scope(db: Session, user, document: Document, *, read_teaching: bool = False) -> bool:
    if document.collection == ACADEMIC_TEACHING_COLLECTION:
        if not read_teaching:
            return document.owner_user_id == user.id
        if not permitted_teaching_document(db, user, document):
            return False
    elif document.owner_user_id == user.id:
        return True
    if not document.collection or document.visibility != "team" or document.team_value != user.team_value:
        return False
    return db.query(ResearchWorkspace.id).filter(
        ResearchWorkspace.collection == document.collection,
        shared_workspace_clause(user),
        ResearchWorkspace.status == "active",
        ResearchWorkspace.deleted_at.is_(None),
    ).first() is not None


class DocumentDeleteError(RuntimeError):
    def __init__(self, message: str, *, vectors_deleted: bool = False) -> None:
        super().__init__(message)
        self.vectors_deleted = vectors_deleted


class EvidenceInUseError(DocumentDeleteError):
    pass


def _rebuild_hybrid_index_safely(store, *, reason: str) -> None:
    try:
        rebuild_hybrid_index(store.get_all_documents())
    except Exception as exc:
        logger.warning("Failed to rebuild hybrid index after %s: %s", reason, exc)


def _delete_document_instance(
    repository: DocumentRepository,
    store,
    document: Document,
    *,
    rebuild_index: bool,
    legacy_proof: LegacyProof | None = None,
) -> bool:
    document = _begin_evidence_mutation(repository.db, document.id, legacy_proof=legacy_proof)
    vector_ids = [chunk.vector_id for chunk in document.chunks if chunk.vector_id]
    vectors_deleted = False
    if vector_ids:
        try:
            if store.delete_by_ids(vector_ids) is False:
                raise RuntimeError("Vector deletion was not confirmed")
            vectors_deleted = True
        except Exception as exc:
            raise DocumentDeleteError(
                f"Failed to delete Milvus vectors for document {document.id}: {exc}",
                vectors_deleted=False,
            ) from exc

    try:
        if legacy_proof is not None and not locally_valid_legacy_proof(legacy_proof):
            raise EvidenceInUseError("Legacy control-plane proof expired")
        repository.delete_document(document)
        repository.commit()
    except Exception as exc:
        repository.rollback()
        logger.exception(
            "Milvus vectors were deleted but MySQL commit failed for document %s",
            document.id,
        )
        if vectors_deleted:
            try:
                document.status = "failed"
                repository.commit()
            except Exception:
                repository.rollback()
                logger.exception("Failed to mark document %s unavailable", document.id)
        if rebuild_index and vectors_deleted:
            _rebuild_hybrid_index_safely(
                store,
                reason=f"document {document.id} delete rollback path",
            )
        raise DocumentDeleteError(
            f"MySQL commit failed for document {document.id}",
            vectors_deleted=vectors_deleted,
        ) from exc

    if rebuild_index and vectors_deleted:
        _rebuild_hybrid_index_safely(store, reason=f"document {document.id} delete")
    return vectors_deleted


def update_document_visibility(
    db: Session,
    user,
    document_id: int,
    visibility: str,
    vector_store=None,
) -> Document:
    repository = DocumentRepository(db)
    visibility = validate_visibility(visibility)
    document = get_manageable_document(db, user, document_id)
    previous_visibility = document.visibility
    if visibility == previous_visibility:
        return document

    document = _begin_evidence_mutation(db, document_id, require_ready=True)
    if not can_manage_document(user, document) or not _can_access_scope(db, user, document):
        raise _not_found()
    previous_visibility = document.visibility
    if visibility == previous_visibility:
        _finish_evidence_mutation(db, document_id)
        return document
    store = _existing_document_store(document, vector_store)
    vector_ids = [chunk.vector_id for chunk in document.chunks if chunk.vector_id]
    new_metadata = {vector_id: {"visibility": visibility} for vector_id in vector_ids}
    previous_metadata = {
        vector_id: {"visibility": previous_visibility}
        for vector_id in vector_ids
    }

    document.visibility = visibility
    for chunk in document.chunks:
        chunk.meta = {**(chunk.meta or {}), "visibility": visibility}
    try:
        updated = store.bulk_upsert_metadata(new_metadata)
        if updated != len(new_metadata):
            raise RuntimeError(
                f"Updated {updated} of {len(new_metadata)} document vectors"
            )
        rebuild_hybrid_index(store.get_all_documents())
        repository.commit()
        _finish_evidence_mutation(db, document_id)
    except Exception:
        repository.rollback()
        try:
            store.bulk_upsert_metadata(previous_metadata)
            rebuild_hybrid_index(store.get_all_documents())
        except Exception:
            logger.exception(
                "Failed to restore vector metadata after visibility update failure for document %s",
                document_id,
            )
        raise
    repository.refresh(document)
    return document


def delete_document(db: Session, user, document_id: int, vector_store=None, *, legacy_proof: LegacyProof | None = None) -> None:
    repository = DocumentRepository(db)
    document = get_deletable_document(db, user, document_id)
    store = _existing_document_store(document, vector_store)
    _delete_document_instance(repository, store, document, rebuild_index=True, legacy_proof=legacy_proof)


def delete_documents(db: Session, user, document_ids: list[int], vector_store=None) -> dict[str, int | list[int]]:
    repository = DocumentRepository(db)
    normalized_ids = list(dict.fromkeys(document_ids))
    documents = repository.list_documents_by_ids(normalized_ids)
    documents_by_id = {document.id: document for document in documents}

    deleted_ids: list[int] = []
    rejected_ids: list[int] = []
    missing_ids: list[int] = []
    failed_ids: list[int] = []
    any_vectors_deleted = False

    for document_id in normalized_ids:
        document = documents_by_id.get(document_id)
        if document is None:
            missing_ids.append(document_id)
            continue
        if not can_delete_document(user, document) or not _can_access_scope(db, user, document):
            rejected_ids.append(document_id)
            continue
        try:
            store = _existing_document_store(document, vector_store)
            any_vectors_deleted = _delete_document_instance(
                repository,
                store,
                document,
                rebuild_index=False,
            ) or any_vectors_deleted
            deleted_ids.append(document_id)
        except DocumentDeleteError as exc:
            any_vectors_deleted = exc.vectors_deleted or any_vectors_deleted
            failed_ids.append(document_id)

    if any_vectors_deleted:
        rebuild_hybrid_index()

    return {
        "deleted_ids": deleted_ids,
        "rejected_ids": rejected_ids,
        "missing_ids": missing_ids,
        "failed_ids": failed_ids,
        "deleted_count": len(deleted_ids),
    }
