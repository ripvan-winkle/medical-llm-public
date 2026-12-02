from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import asdict, fields

from app.ai.rag.rag_types import RAGQueryPlan

_KEY = secrets.token_bytes(32)


def _digest(plan: RAGQueryPlan) -> str:
    payload = {item.name: getattr(plan, item.name) for item in fields(plan)
               if item.name not in {'admission_signature', 'admission_lease'}}
    payload['citations'] = [asdict(citation) for citation in plan.citations]
    if plan.evidence_matrix is not None:
        payload['evidence_matrix'] = asdict(plan.evidence_matrix)
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str).encode()
    return hmac.new(_KEY, data, hashlib.sha256).hexdigest()


def seal_plan(plan: RAGQueryPlan, user_id: int | None, collection: str | None) -> None:
    plan.admission_user_id = user_id
    plan.admission_collection = collection
    plan.admission_signature = _digest(plan)


def verify_plan(plan: RAGQueryPlan, user_id: int | None, collection: str | None) -> bool:
    return (isinstance(plan, RAGQueryPlan) and isinstance(plan.admission_signature, str)
            and plan.admission_user_id == user_id and plan.admission_collection == collection
            and hmac.compare_digest(plan.admission_signature, _digest(plan)))
