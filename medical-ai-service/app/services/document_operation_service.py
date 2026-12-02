from __future__ import annotations

import hashlib
import json
import os
import uuid
from typing import Any
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.rag.hybrid_search import HybridSearcher, rebuild_hybrid_index
from app.ai.rag.rag_service import rag_service
from app.db.models import Document, DocumentChunk, DocumentOperation, ResearchWorkspace, User
from app.services.document_service import get_visible_document
from app.services.permission_service import validate_visibility
from app.services.worker_identity import NODE_ID, owner_is_dead


def _locked_upload(db: Session, user_id: int, operation_id: str):
    user = db.query(User).filter(User.id == user_id).with_for_update().populate_existing().one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="Account is unavailable")
    preview = db.query(DocumentOperation).filter_by(user_id=user_id, operation_id=operation_id).first()
    document_id = preview.document_id if preview else None
    document = None
    if document_id is not None:
        document = db.query(Document).filter_by(id=document_id).with_for_update().populate_existing().one_or_none()
    operation = (db.query(DocumentOperation).filter_by(user_id=user_id, operation_id=operation_id)
                 .with_for_update().populate_existing().first())
    if (operation is None) != (preview is None) or (operation and operation.document_id != document_id):
        raise HTTPException(status_code=409, detail="Upload state changed")
    return user, operation, document


def ingest_document_once(db: Session, user: User, *, operation_id: str, collection: str,
                         chunks: list[dict[str, Any]], source_type: str, filename: str | None,
                         metadata: dict[str, Any] | None, visibility: str, source_hash: str) -> tuple[Document, list[DocumentChunk]]:
    if not operation_id or len(operation_id) > 64 or not chunks:
        raise ValueError("Invalid upload operation or empty document")
    visibility = validate_visibility(visibility)
    fingerprint = hashlib.sha256(json.dumps({"collection": collection, "chunks": chunks, "source_type": source_type,
        "filename": filename, "metadata": metadata, "visibility": visibility, "source_hash": source_hash},
        ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    try:
        user, operation, locked_document = _locked_upload(db, user.id, operation_id)
        if operation:
            if operation.fingerprint != fingerprint:
                raise HTTPException(status_code=409, detail="Upload operation ID does not match the original request")
            if operation.document_id is None:
                raise HTTPException(status_code=410, detail="Upload document no longer exists")
            document = get_visible_document(db, user, operation.document_id)
            if locked_document is None or locked_document.id != document.id:
                raise HTTPException(status_code=409, detail="Upload document changed")
            document = locked_document
            if document.evidence_mutating:
                raise HTTPException(status_code=409, detail="Document mutation is active or unconfirmed")
            if document.collection != collection:
                raise HTTPException(status_code=403, detail="Upload workspace is no longer available")
            if operation.state == "complete":
                if document.status != "indexed":
                    raise HTTPException(status_code=409, detail="Uploaded document is not available")
                result = list(document.chunks)
                db.commit()
                return document, result
            if operation.state == "running":
                raise HTTPException(status_code=409, detail="Upload is running or its outcome is unknown")
            if operation.state != "failed":
                raise HTTPException(status_code=409, detail="Upload state is not recoverable")
            operation.state = "running"
            document.status = "processing"
            document.authorization_revision += 1
        else:
            document = Document(user_id=user.id, owner_user_id=user.id, team_value=user.team_value,
                visibility=visibility, collection=collection, filename=filename, source_type=source_type,
                status="processing", chunk_count=len(chunks), meta=metadata or {})
            db.add(document)
            db.flush()
            operation = DocumentOperation(user_id=user.id, operation_id=operation_id, fingerprint=fingerprint,
                                          document_id=document.id, state="running")
            db.add(operation)
        operation.worker_node, operation.worker_pid, operation.attempt_id = NODE_ID, os.getpid(), uuid.uuid4().hex
        attempt_id = operation.attempt_id
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Upload operation already exists") from exc
    except Exception:
        db.rollback()
        raise

    try:
        vector_docs: list[dict[str, Any]] = []
        ids = []
        for index, chunk in enumerate(chunks):
            text = str(chunk.get("content") or "").strip()
            if not text:
                raise ValueError("Document chunk is empty")
            identity = {**(chunk.get("metadata") or {}), "document_id": document.id, "chunk_index": index,
                "filename": filename, "source_type": source_type, "user_id": user.id, "owner_user_id": user.id,
                "team_value": user.team_value, "visibility": visibility, "collection": collection}
            vector_docs.append({"content": text, "metadata": identity})
            ids.append(hashlib.sha256(f"{user.id}:{operation_id}:{index}".encode()).hexdigest())
        store = rag_service.vector_store_for(collection)
        if store.upsert_documents_with_ids(vector_docs, ids) != ids:
            raise RuntimeError("Vector store did not confirm all upload IDs")
        rows = store.get_documents_by_ids(ids)
        indexed = {str(row.get("id")): row for row in rows}
        if set(indexed) != set(ids) or any(indexed[vid].get("content") != item["content"] or indexed[vid].get("metadata") != item["metadata"] for vid, item in zip(ids, vector_docs)):
            raise RuntimeError("Vector write could not be verified")
        all_rows = store.get_all_documents(limit=10000)
        if store.count_documents() != len(all_rows):
            raise RuntimeError("Sparse index corpus is incomplete")
        searcher = HybridSearcher()
        searcher.build_index(all_rows)
        if not searcher.is_built or len(searcher.documents) != len(all_rows):
            raise RuntimeError("Sparse index is not ready")
        user, current, locked_document = _locked_upload(db, user.id, operation_id)
        if (current is None or current.id != operation.id or current.state != "running"
            or current.attempt_id != attempt_id or locked_document is None or locked_document.id != document.id):
            raise HTTPException(status_code=409, detail="Upload operation has been superseded")
        document = locked_document
        existing = db.query(DocumentChunk).filter_by(document_id=document.id).order_by(DocumentChunk.chunk_index).all()
        if existing:
            if len(existing) != len(ids) or any(c.vector_id != vid or c.content != item["content"] for c, vid, item in zip(existing, ids, vector_docs)):
                raise RuntimeError("Existing upload chunks do not match operation")
            result_chunks = existing
        else:
            result_chunks = [DocumentChunk(document_id=document.id, chunk_index=i, content=item["content"],
                vector_id=ids[i], meta={**item["metadata"], "vector_id": ids[i]}) for i, item in enumerate(vector_docs)]
            db.add_all(result_chunks)
        document.status = "indexed"
        document.authorization_revision += 1
        current.state = "complete"
        current.attempt_id = None
        rebuild_hybrid_index()
        db.commit()
        for chunk in result_chunks:
            db.refresh(chunk)
        return document, result_chunks
    except Exception:
        db.rollback()
        user, current, failed_document = _locked_upload(db, user.id, operation_id)
        if current and current.state == "running" and current.attempt_id == attempt_id:
            current.state = "failed"
            current.attempt_id = None
            if current.document_id is not None:
                if failed_document:
                    failed_document.status = "failed"
                    failed_document.authorization_revision += 1
            db.commit()
        raise


def document_operation_status(db: Session, user: User, operation_id: str) -> dict[str, Any]:
    user, operation, locked_document = _locked_upload(db, user.id, operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Upload operation not found")
    if operation.document_id is None:
        raise HTTPException(status_code=410, detail="Upload document no longer exists")
    document = get_visible_document(db, user, operation.document_id)
    if locked_document is None or locked_document.id != document.id:
        raise HTTPException(status_code=409, detail="Upload document changed")
    document = locked_document
    workspace = db.query(ResearchWorkspace).filter_by(collection=document.collection, owner_user_id=user.id, status="active").one_or_none()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Upload workspace is not available")
    if operation.state == "running" and owner_is_dead(operation.worker_node, operation.worker_pid):
        operation.state, operation.attempt_id = "failed", None
        document.status = "failed"
        document.authorization_revision += 1
    result = {"operation_id": operation.operation_id, "state": operation.state,
              "document_id": document.id, "collection": document.collection,
              "filename": document.filename, "source_type": document.source_type,
              "workspace_key": workspace.key, "visibility": document.visibility}
    db.commit()
    return result
