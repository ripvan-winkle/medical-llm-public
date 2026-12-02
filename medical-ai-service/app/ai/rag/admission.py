from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.db.session import SessionLocal
from app.services.evidence_admission_service import EvidenceAdmissionError, acquire_evidence_admission


def _acquire(user_id: int, collection: str, citations: list[Any], call_id: str, attempt_id: str) -> None:
    hits = [{'id': citation.vector_id, 'content': citation.content, 'metadata': citation.metadata} for citation in citations]
    with SessionLocal() as db:
        acquire_evidence_admission(db, user_id=user_id, collection=collection, hits=hits,
                                   call_id=call_id, attempt_id=attempt_id)


async def admit_citations(user_id: int | None, collection: str | None, citations: list[Any]) -> str:
    if user_id is None or not collection or not citations:
        raise EvidenceAdmissionError('Cannot verify evidence scope')
    call_id, attempt_id = uuid.uuid4().hex, uuid.uuid4().hex
    # If cancellation races the commit, the durable unknown admission remains closed.
    await asyncio.to_thread(_acquire, user_id, collection, citations, call_id, attempt_id)
    return attempt_id
