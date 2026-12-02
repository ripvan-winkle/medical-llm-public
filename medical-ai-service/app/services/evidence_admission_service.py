from __future__ import annotations

import os
from contextlib import asynccontextmanager
import re
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Document, EvidenceAdmission, ResearchWorkspace, User
from app.services.worker_identity import NODE_ID

WORKER_ID = f'{NODE_ID or "unknown"}:{os.getpid()}:{uuid.uuid4().hex}'


class EvidenceAdmissionError(RuntimeError):
    pass


def acquire_evidence_admission(db: Session, *, user_id: int, collection: str, hits: list[dict[str, Any]],
                               call_id: str, attempt_id: str, worker_id: str = WORKER_ID) -> None:
    if not hits or not call_id or not attempt_id or not worker_id or not collection:
        raise EvidenceAdmissionError('Evidence identity is incomplete')
    doc_ids = []
    for hit in hits:
        metadata = hit.get('metadata')
        document_id = metadata.get('document_id') if isinstance(metadata, dict) else None
        if not isinstance(document_id, int) or isinstance(document_id, bool) or document_id <= 0:
            raise EvidenceAdmissionError('Evidence document identity is missing')
        doc_ids.append(document_id)
    user = db.query(User).filter_by(id=user_id, is_active=True).with_for_update().populate_existing().one_or_none()
    if user is None:
        raise EvidenceAdmissionError('User unavailable')
    # Lock the workspace and documents in deterministic order before validating current state.
    workspaces = (db.query(ResearchWorkspace).filter_by(collection=collection, status='active')
                  .order_by(ResearchWorkspace.id).with_for_update().populate_existing().all())
    if not workspaces:
        raise EvidenceAdmissionError('Workspace unavailable')
    documents = (db.query(Document).filter(Document.id.in_(sorted(set(doc_ids)))).order_by(Document.id)
                 .with_for_update().populate_existing().all())
    if len(documents) != len(set(doc_ids)) or any(d.evidence_mutating for d in documents):
        raise EvidenceAdmissionError('Evidence is mutating or unavailable')
    if re.fullmatch(r'workspace-[0-9]+', collection):
        from app.services.legacy_index_service import verified_scoped_hits
        verified = verified_scoped_hits(db, user_id, collection, hits)
    else:
        from app.services.retrieval_access_service import verified_collection_hits
        verified = verified_collection_hits(db, user_id, collection, hits)
    if len(verified) != len(hits):
        raise EvidenceAdmissionError('Evidence is not currently authorized')
    if db.query(EvidenceAdmission.id).filter_by(attempt_id=attempt_id).with_for_update().first() is not None:
        raise EvidenceAdmissionError('Attempt identity already exists')
    db.add_all([EvidenceAdmission(document_id=doc.id, user_id=user_id, collection=collection,
                                  call_id=call_id, attempt_id=attempt_id, worker_id=worker_id)
                for doc in documents])
    db.commit()


def release_evidence_admission(db: Session, *, attempt_id: str, worker_id: str = WORKER_ID) -> None:
    rows = db.query(EvidenceAdmission).filter_by(attempt_id=attempt_id, worker_id=worker_id).all()
    ids = sorted({row.document_id for row in rows})
    if ids:
        db.query(Document).filter(Document.id.in_(ids)).order_by(Document.id).with_for_update().all()
        for row in rows:
            db.delete(row)
    db.commit()


def validate_publication(user_id: int, conversation_id: int, citations: list[dict[str, Any]]) -> None:
    from app.db.models import Conversation
    from app.db.session import SessionLocal
    from app.services.citation_access_service import evidence_is_accessible
    from app.services.guest_access_service import check_guest_expiry

    with SessionLocal() as db:
        user = db.query(User).filter_by(id=user_id, is_active=True).one_or_none()
        conversation = db.query(Conversation).filter_by(id=conversation_id, user_id=user_id, deleted_at=None).one_or_none()
        if user is None or conversation is None:
            raise EvidenceAdmissionError('Publication authorization is unavailable')
        check_guest_expiry(user)
        if not evidence_is_accessible(db, user, conversation, {'citations': citations}):
            raise EvidenceAdmissionError('Evidence changed before publication')


@asynccontextmanager
async def admitted_publication(result: Any, user_id: int, conversation_id: int):
    lease = getattr(result, 'admission_lease', None)
    try:
        if lease is not None:
            import asyncio
            await asyncio.to_thread(validate_publication, user_id, conversation_id, result.citation_dicts())
        yield
    finally:
        if lease is not None:
            await lease.finish_consumer()
