"""Read and bind bounded, currently shared academic evidence."""

import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Document, DocumentChunk, ResearchWorkspace, User
from app.services.member_chat_operations import MemberContext, is_academic_member, lock_member_operation
from app.services.request_boundary_foundation import BoundaryError, hash_boundary_text, hash_chunk_location
from app.services.workspace_access import teaching_workspace_clause

TEAM_EVIDENCE_MODE = "academic-team-evidence"
_LEGACY_LOGICAL = frozenset({"v33-research", "v33-papers"})
_FOLLOW_UP = re.compile(r"(?:刚才|上一轮|前面|上文).{0,10}(?:资料|文献|来源|原文)")


class TeamRetrievalUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class TeamHit:
    vector_id: str
    document_id: int
    logical_collection: str | None
    content: str
    metadata: dict[str, Any]
    score: float


def physical_collection(logical: str | None) -> str:
    if not logical or logical in _LEGACY_LOGICAL:
        return settings.MILVUS_COLLECTION_NAME
    match = re.fullmatch(r"workspace-([0-9]+)", logical)
    return f"{settings.MILVUS_WORKSPACE_PREFIX}{match.group(1)}" if match else logical


def eligible_document(db: Session, user: User, document: Document) -> dict[str, Any]:
    if (
        not is_academic_member(user) or document.visibility != "team"
        or document.team_value != user.team_value or document.evidence_mutating
        or document.status not in {"indexed", "ready"}
        or (not document.source_generation and document.collection not in _LEGACY_LOGICAL)
    ):
        raise BoundaryError("evidence_changed")
    scope = []
    if document.collection:
        scope = (db.query(ResearchWorkspace)
                 .filter_by(collection=document.collection)
                 .filter(~teaching_workspace_clause())
                 .order_by(ResearchWorkspace.id)
                 .with_for_update().populate_existing().limit(2).all())
    if (len(scope) > 1 or (scope and (scope[0].status != "active" or scope[0].deleted_at is not None))
        or (not scope and re.fullmatch(r"workspace-[0-9]+", document.collection or ""))):
        raise BoundaryError("evidence_changed")
    return {
        "id": document.id, "owner_user_id": document.owner_user_id, "collection": document.collection,
        "generation": document.source_generation, "revision": document.authorization_revision,
        "attribution_hash": hash_boundary_text(json.dumps((document.meta or {}).get("academic_teaching"), sort_keys=True)),
        "workspace": [scope[0].id, scope[0].authorization_revision] if scope else None,
    }


def chunk_fingerprint(chunk: DocumentChunk) -> dict[str, Any]:
    return {
        "id": chunk.id, "document_id": chunk.document_id, "chunk_index": chunk.chunk_index,
        "vector_id": chunk.vector_id, "sha256": hash_boundary_text(chunk.content),
        "location_sha256": hash_chunk_location(chunk.meta),
    }


def _matching_hit(hit: TeamHit, doc: Document, chunk: DocumentChunk) -> bool:
    identity = {
        "document_id": doc.id, "chunk_index": chunk.chunk_index, "owner_user_id": doc.owner_user_id,
        "team_value": doc.team_value, "visibility": doc.visibility, "collection": doc.collection,
    }
    sql_metadata = chunk.meta or {}
    if doc.collection == "personal_library_v1_2" and sql_metadata.get("collection") is None:
        # This verified layout predates redundant collection metadata in the chunk row.
        sql_metadata = {**sql_metadata, "collection": doc.collection}
    return (
        hit.logical_collection == doc.collection and hit.content == chunk.content
        and chunk.vector_id == hit.vector_id
        and all(hit.metadata.get(key) == val and sql_metadata.get(key) == val for key, val in identity.items())
        and hash_chunk_location(hit.metadata) == hash_chunk_location(chunk.meta)
    )


def _logical_groups(db: Session, user: User) -> list[str | None]:
    blocked = exists().where(
        ResearchWorkspace.collection == Document.collection, ~teaching_workspace_clause(),
        (ResearchWorkspace.status != "active") | ResearchWorkspace.deleted_at.is_not(None),
    )
    rows = (db.query(Document.collection).filter(
        Document.visibility == "team", Document.team_value == user.team_value,
        Document.status.in_(("ready", "indexed")), Document.evidence_mutating.is_(False),
        exists().where(DocumentChunk.document_id == Document.id), ~blocked,
    ).distinct().all())
    return [row[0] for row in rows]


def relevant_passage(query: str, passage: str) -> bool:
    from app.ai.rag.hybrid_search import tokenize
    from app.ai.rag.medical_terms import JIEBA_MEDICAL_TERMS

    # Dense similarity proposes candidates; require independent lexical support.
    terms = {word for word in tokenize(query) if len(word) >= 2} - {
        "什么", "怎么", "如何", "可以", "一下", "一些", "请问", "帮我", "这个", "那个",
        "what", "how", "does", "the", "is", "can", "please", "about", "help",
    }
    content = passage.casefold()
    matched = {word for word in terms if word in content}
    return bool(matched.intersection(JIEBA_MEDICAL_TERMS) or len(matched) >= 2
                or (len(terms) == 1 and any(len(word) >= 3 for word in matched)))


def search_team(context: MemberContext) -> list[TeamHit]:
    from app.ai.embedding import get_embedding
    from app.ai.vector_store.impl.milvus_store import MilvusStore

    with context.factory() as db:
        _, user, _, _ = lock_member_operation(db, context)
        if not is_academic_member(user):
            raise BoundaryError("access_changed")
        logical_groups = _logical_groups(db, user)
        team = user.team_value
        query = context.question
        if _FOLLOW_UP.search(query):
            query, source_document_ids = _follow_up(db, context)
        else:
            source_document_ids = []
    if not logical_groups:
        return []
    if len(logical_groups) > settings.ACADEMIC_TEAM_MAX_COLLECTIONS:
        raise TeamRetrievalUnavailable("team_collection_limit")
    try:
        if settings.EMBEDDING_PROVIDER.lower() not in {"qwen3", "bge"}:
            raise TeamRetrievalUnavailable("nonlocal_embedding")
        embedding = get_embedding()
        vector = embedding.embed_query(query)
        stores: dict[str, MilvusStore] = {}
        hits: list[TeamHit] = []
        for logical in sorted(logical_groups, key=lambda value: value or ""):
            physical = physical_collection(logical)
            if physical not in stores:
                stores[physical] = MilvusStore(physical, embedding, create_if_missing=False)
            expr = f'metadata["visibility"] == "team" and metadata["team_value"] == {json.dumps(team)}'
            if logical is not None:
                expr += f' and metadata["collection"] == {json.dumps(logical)}'
            if source_document_ids:
                expr += f' and metadata["document_id"] in {json.dumps(source_document_ids)}'
            rows = stores[physical].search_embedding(vector, settings.RAG_TOP_K, expr, strong=True)
            for row in rows:
                metadata = row.get("metadata")
                if not isinstance(metadata, dict) or metadata.get("collection") != logical:
                    continue
                if type(metadata.get("document_id")) is not int or not isinstance(row["id"], str):
                    continue
                if (isinstance(row.get("content"), str) and float(row["score"]) >= settings.RAG_MIN_SCORE
                    and relevant_passage(query, row["content"])):
                    hits.append(TeamHit(row["id"], metadata["document_id"], logical, row["content"],
                                        metadata, float(row["score"])))
    except Exception as exc:
        raise TeamRetrievalUnavailable("team_search_failed") from exc
    if not hits:
        return []
    with context.factory() as db:
        _, user, _, _ = lock_member_operation(db, context)
        if not is_academic_member(user):
            raise BoundaryError("access_changed")
        allowed = {row[0] for row in db.query(Document.id).filter(
            Document.id.in_({hit.document_id for hit in hits}),
            Document.visibility == "team", Document.team_value == user.team_value,
            Document.status.in_(("ready", "indexed")), Document.evidence_mutating.is_(False),
        )}
    eligible_hits = [hit for hit in hits if hit.document_id in allowed]
    return sorted(eligible_hits, key=lambda hit: (-hit.score, hit.vector_id))[:settings.RAG_TOP_K]


def _follow_up(db: Session, context: MemberContext) -> tuple[str, list[int]]:
    from app.db.models import Message
    from app.services.request_boundary_publication import lock_publication_dependencies

    rows = (db.query(Message).filter_by(conversation_id=context.conversation_id, role="assistant")
            .filter(Message.id < context.message_id).order_by(Message.id.desc()).limit(5).all())
    for row in rows:
        meta = row.meta or {}
        if not meta.get("used_knowledge_base") or meta.get("answer_mode") != "auto":
            continue
        attempt = meta.get("protected_attempt")
        if not isinstance(attempt, str):
            raise BoundaryError("history_unavailable")
        receipt, _, _, _ = lock_publication_dependencies(db, attempt)
        doc_ids = [item["id"] for item in receipt.dependencies["documents"]]
        source_questions = receipt.dependencies.get("messages", [])
        if not source_questions or not doc_ids:
            raise BoundaryError("history_unavailable")
        prior = db.get(Message, source_questions[-1]["id"])
        if prior is None or prior.role != "user":
            raise BoundaryError("history_unavailable")
        return prior.content, doc_ids
    return context.question, []


def bind_team_hits(db: Session, user: User, hits: list[TeamHit]):
    from app.services.request_boundary_foundation import lock_boundary_row

    document_snapshots: dict[int, dict[str, Any]] = {}
    chunks = []
    citations = []
    docs = {}
    for doc_id in sorted({hit.document_id for hit in hits}):
        doc = lock_boundary_row(db, Document, doc_id)
        if doc is None:
            raise BoundaryError("evidence_changed")
        document_snapshots[doc_id] = eligible_document(db, user, doc)
        docs[doc_id] = doc
    for hit in hits:
        matched = (db.query(DocumentChunk).filter_by(vector_id=hit.vector_id)
                   .with_for_update().populate_existing().limit(2).all())
        if len(matched) != 1 or matched[0].document_id != hit.document_id:
            raise BoundaryError("evidence_changed")
        chunk = matched[0]
        doc = docs[hit.document_id]
        if not _matching_hit(hit, doc, chunk):
            raise BoundaryError("evidence_changed")
        location = chunk.meta or {}
        source = (doc.meta or {}).get("academic_teaching")
        citation = {
            "content": chunk.content, "filename": doc.filename, "document_id": doc.id,
            "chunk_index": chunk.chunk_index, "vector_id": chunk.vector_id, "score": hit.score,
            "page_start": location.get("page_start"), "page_end": location.get("page_end"),
            "section_label": (source or {}).get("publisher_locator") or location.get("section_label"),
            "metadata": {"academic_teaching": source} if source else None,
        }
        chunks.append(chunk_fingerprint(chunk))
        citations.append(citation)
    return list(document_snapshots.values()), chunks, citations
