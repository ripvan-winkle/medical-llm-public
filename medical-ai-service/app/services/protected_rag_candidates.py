"""Select local retrieval candidates; MySQL remains the content source."""

from __future__ import annotations

import hashlib
import copy
import uuid

from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from fastapi import HTTPException

from app.core.config import settings
from app.db.models import (
    Conversation,
    ChatOperation,
    Document,
    DocumentChunk,
    Message,
    ResearchWorkspace,
    User,
)
from app.services.request_boundary_foundation import (
    BoundaryError,
    Claim,
    RequestedChunk,
    hash_chunk_location,
    assistant_dependency,
    lock_boundary_row,
    hash_boundary_text,
)
from app.services.citation_access_service import safe_message
from app.services.workspace_access import can_access_workspace, is_teaching_workspace, teaching_document_clause


def retrieval_history(db: Session, *, user_id: int, conversation_id: int, message_id: int):
    """Select bounded authorized messages and bind exactly what retrieval uses."""
    user = db.get(User, user_id)
    conversation = db.get(Conversation, conversation_id)
    if user is None or not user.is_active or user.is_guest or conversation is None or conversation.user_id != user_id:
        raise BoundaryError("access_changed")
    workspace = db.get(ResearchWorkspace, conversation.workspace_id)
    if (conversation.deleted_at is not None or workspace is None or workspace.status != "active"
        or not can_access_workspace(user, workspace)):
        raise BoundaryError("access_changed")
    scope = (user.authorization_revision, conversation.authorization_revision,
             workspace.authorization_revision, workspace.id, workspace.collection)
    rows = (db.query(Message).filter(Message.conversation_id == conversation_id,
            Message.role.in_(("user", "assistant")), Message.id <= message_id)
            .order_by(Message.id.desc()).limit(10).all())
    selected = []
    for row in reversed(rows):
        if row.role == "assistant":
            if not row.generation_completed:
                continue
            content, metadata = safe_message(db, user, conversation, row)
            if content != row.content or metadata != row.meta:
                continue
            try:
                entry, _ = assistant_dependency(db, row, user_id, conversation_id, lock=False)
            except BoundaryError:
                continue
            selected.append((row.id, row.role, row.content, entry["sha256"],
                             entry["metadata_sha256"], entry["parent_dependencies_sha256"]))
        elif row.content:
            selected.append((row.id, row.role, row.content, hash_boundary_text(row.content), None, None))
    if not selected or selected[-1][0] != message_id or selected[-1][1] != "user":
        raise BoundaryError("history_unavailable")
    saved_scope = conversation.source_scope
    current = db.get(Message, message_id)
    metadata = current.meta if current is not None and isinstance(current.meta, dict) else {}
    if metadata.get('source_scope_revision') != conversation.source_scope_revision:
        raise BoundaryError('evidence_changed')
    if saved_scope is not None:
        from app.services.conversation_source_scope import read_scope
        try:
            read_scope(db, user_id, conversation_id)
        except HTTPException as exc:
            raise BoundaryError('access_changed' if exc.status_code == 404 else 'evidence_changed') from None
        entries = saved_scope.get('documents') if isinstance(saved_scope, dict) else None
        if not isinstance(entries, list) or not entries:
            raise BoundaryError('evidence_changed')
        # A server-recorded revision on the originating user message binds each
        # completed answer to the scope under which that turn was created.
        prior_ids = [row[0] for row in selected[:-1]]
        operations = (db.query(ChatOperation).filter(ChatOperation.conversation_id == conversation_id,
                      or_(ChatOperation.user_message_id.in_(prior_ids),
                          ChatOperation.assistant_message_id.in_(prior_ids))).all())
        eligible = set()
        for operation in operations:
            origin = db.get(Message, operation.user_message_id)
            if (origin is not None and isinstance(origin.meta, dict)
                and origin.meta.get('source_scope_revision') == conversation.source_scope_revision):
                eligible.add(origin.id)
                if operation.state == 'complete' and operation.assistant_message_id:
                    eligible.add(operation.assistant_message_id)
        selected = [row for row in selected[:-1] if row[0] in eligible] + selected[-1:]
        document_ids = saved_scope.get('active_document_ids') or [item['id'] for item in entries]
        chunks = (db.query(DocumentChunk).filter(DocumentChunk.document_id.in_(document_ids))
                  .order_by(DocumentChunk.id).all())
        if not chunks or len(chunks) > 10000 or any(not chunk.vector_id for chunk in chunks):
            raise BoundaryError('evidence_changed')
        source_scope = (conversation.source_scope_revision,
                        tuple((item['id'], item['generation'], item['revision']) for item in entries),
                        tuple(chunk.vector_id for chunk in chunks), copy.deepcopy(saved_scope), tuple(document_ids))
    else:
        source_scope = (conversation.source_scope_revision, (), (), None, ())
    if sum(len(row[2].encode()) for row in selected) > 16000:
        raise BoundaryError("history_unavailable")
    history = tuple((row[0], row[3], row[4], row[5]) for row in selected)
    if len(selected) == 1:
        return selected[-1][2], history, scope, source_scope
    query = "\n".join(("用户" if role == "user" else "助手") + "：" + content
                      for _, role, content, *_ in selected)
    return query, history, scope, source_scope


async def scoped_local_candidates(service, question, *, vector_ids, user_id, team_value, role, collection):
    """Retrieve only selected registered vector identities."""
    import json
    from app.ai.rag.hybrid_search import HybridSearcher, rrf_fuse
    from app.ai.rag.rag_types import RAGCitation
    from app.ai.rag.reranker import get_reranker
    from app.services.permission_service import build_milvus_permission_filter, filter_docs_by_permission

    if settings.EMBEDDING_PROVIDER.lower() not in {'qwen3', 'bge'} or settings.RERANKER_PROVIDER.lower() not in {'qwen3', 'bge', 'keyword'}:
        raise BoundaryError('authorization_unavailable')
    store = service.vector_store_for(collection)
    expr = 'id in [' + ', '.join(json.dumps(item) for item in vector_ids) + ']'
    expr += ' && (' + build_milvus_permission_filter(user_id, team_value, role) + ')'
    dense = store.similarity_search(question, top_k=settings.RAG_TOP_K, filter_expr=expr)
    selected = set(vector_ids)
    dense = [doc for doc in dense if str(doc.get('id')) in selected]
    sparse = []
    if settings.RAG_HYBRID_ENABLED:
        source = [doc for doc in store.get_documents_by_ids(list(vector_ids)) if str(doc.get('id')) in selected]
        source = filter_docs_by_permission(source, user_id=user_id, team_value=team_value, role=role)
        index = HybridSearcher()
        index.build_index(source)
        sparse = index.search(question, top_k=settings.RAG_TOP_K) if index.is_built else []
    docs = rrf_fuse(dense, sparse, top_k=settings.RAG_TOP_K, rrf_k=settings.RRF_K,
                    dense_weight=settings.RAG_DENSE_WEIGHT, sparse_weight=settings.RAG_SPARSE_WEIGHT) if settings.RAG_HYBRID_ENABLED else dense
    docs = filter_docs_by_permission(docs, user_id=user_id, team_value=team_value, role=role)
    docs = [doc for doc in docs if str(doc.get('id')) in selected and (doc.get('metadata') or {}).get('collection') == collection]
    docs = get_reranker().rerank(question, docs)
    return [RAGCitation.from_document(doc) for doc in docs if float(doc.get('score') or 0) >= settings.RAG_MIN_SCORE][:settings.RAG_TOP_K]


async def local_candidates(
    service, question: str, *, user_id: int, team_value: str, role: str, collection: str
):
    if settings.EMBEDDING_PROVIDER.lower() not in {
        "qwen3",
        "bge",
    } or settings.RERANKER_PROVIDER.lower() not in {"qwen3", "bge", "keyword"}:
        raise BoundaryError("authorization_unavailable")
    return await service.retrieve(
        question,
        user_id=user_id,
        team_value=team_value,
        role=role,
        collection=collection,
        top_k=settings.RAG_TOP_K,
        multi_doc_mode=False,
    )


def claim_from_candidates(
    db: Session,
    *,
    user_id: int,
    conversation_id: int,
    message_id: int,
    candidates,
    attempt_id: str,
    slot_id: str,
    history_snapshot=None,
    scope_snapshot=None,
    source_scope_snapshot=None,
) -> Claim:
    user = db.get(User, user_id)
    conversation = db.get(Conversation, conversation_id)
    if (
        user is None
        or conversation is None
        or conversation.user_id != user_id
        or conversation.workspace_id is None
    ):
        raise BoundaryError("access_changed")
    workspace = db.get(ResearchWorkspace, conversation.workspace_id)
    if workspace is None:
        raise BoundaryError("access_changed")
    if scope_snapshot is not None and scope_snapshot != (
        user.authorization_revision, conversation.authorization_revision,
        workspace.authorization_revision, workspace.id, workspace.collection,
    ):
        raise BoundaryError("access_changed")
    message = db.get(Message, message_id)
    if (
        message is None
        or message.conversation_id != conversation_id
        or message.role != "user"
    ):
        raise BoundaryError("history_unavailable")
    if not candidates:
        user = lock_boundary_row(db, User, user_id)
        conversation = lock_boundary_row(db, Conversation, conversation_id)
        workspace = lock_boundary_row(db, ResearchWorkspace, workspace.id)
        if (user is None or not user.is_active or user.is_guest or conversation is None
            or conversation.deleted_at is not None or conversation.user_id != user_id
            or workspace is None or workspace.status != "active"
            or conversation.workspace_id != workspace.id
            or not can_access_workspace(user, workspace)
            or (scope_snapshot is not None and scope_snapshot != (
                user.authorization_revision, conversation.authorization_revision,
                workspace.authorization_revision, workspace.id, workspace.collection))):
            raise BoundaryError("access_changed")
        visible = db.query(Document.id).filter(
            Document.collection == workspace.collection,
            Document.evidence_mutating.is_(False),
            Document.status.in_(("indexed", "ready")),
            or_(Document.owner_user_id == user.id,
                and_(Document.visibility == "team", Document.team_value == user.team_value)),
        )
        if is_teaching_workspace(workspace):
            visible = visible.filter(teaching_document_clause())
        raise BoundaryError("no_match" if visible.with_for_update().first() else "no_documents")
    if len(candidates) > settings.RAG_TOP_K:
        raise BoundaryError("evidence_changed")
    selected = []
    for candidate in candidates:
        doc_id = getattr(candidate, "document_id", None)
        vector_id = getattr(candidate, "vector_id", None)
        if (
            type(doc_id) is not int
            or doc_id <= 0
            or not isinstance(vector_id, str)
            or not vector_id
        ):
            raise BoundaryError("evidence_changed")
        document = db.get(Document, doc_id)
        chunk = (
            db.query(DocumentChunk)
            .filter_by(document_id=doc_id, vector_id=vector_id)
            .one_or_none()
        )
        if (
            document is None
            or chunk is None
            or not document.source_generation
            or not isinstance(chunk.content, str)
        ):
            raise BoundaryError("evidence_changed")
        try:
            if str(uuid.UUID(document.source_generation)) != document.source_generation:
                raise ValueError("noncanonical")
        except (ValueError, TypeError, AttributeError):
            raise BoundaryError("evidence_changed") from None
        selected.append(
            RequestedChunk(
                doc_id,
                chunk.id,
                document.source_generation,
                document.authorization_revision,
                hashlib.sha256(chunk.content.encode()).hexdigest(),
                hash_chunk_location(chunk.meta),
            )
        )
    if len({(item.document_id, item.chunk_id) for item in selected}) != len(selected):
        raise BoundaryError("evidence_changed")
    message_rows = (db.query(Message).filter(Message.conversation_id == conversation_id,
                    Message.role.in_(("user", "assistant")), Message.id <= message_id)
                    .order_by(Message.id.desc()).limit(10).all())
    message_ids = tuple(sorted(row.id for row in message_rows if row.role == "user"))
    assistant_ids = []
    for row in message_rows:
        if row.role != "assistant" or not row.generation_completed:
            continue
        content, metadata = safe_message(db, user, conversation, row)
        if content == row.content and metadata == row.meta and isinstance(metadata, dict) and metadata.get("protected_attempt"):
            assistant_ids.append(row.id)
    if not message_ids or message_id not in message_ids:
        raise BoundaryError("history_unavailable")
    if history_snapshot is not None:
        selected_ids = {item[0] for item in history_snapshot}
        message_ids = tuple(identifier for identifier in message_ids if identifier in selected_ids)
        assistant_ids = [identifier for identifier in assistant_ids if identifier in selected_ids]
    return Claim(
        attempt_id,
        slot_id,
        user_id,
        conversation_id,
        workspace.id,
        message_ids,
        tuple(selected),
        user.authorization_revision,
        conversation.authorization_revision,
        workspace.authorization_revision,
        tuple(sorted(assistant_ids)),
        tuple(history_snapshot or ()),
        source_scope_snapshot,
    )
