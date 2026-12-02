from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Conversation, Document, DocumentChunk, Message, ResearchWorkspace, User
from app.services.citation_access_service import citation_is_accessible


def hash_evidence_payload(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8', errors='strict')).hexdigest()


# The deferred research draft module still imports this name.
_hash = hash_evidence_payload

def utf16_length(text: str) -> int:
    return len(text.encode('utf-16-le', errors='strict')) // 2


def utf16_slice(text: str, start: int, end: int) -> str:
    if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start:
        raise ValueError('Invalid UTF-16 range')
    encoded = text.encode('utf-16-le', errors='strict')
    if end * 2 > len(encoded):
        raise ValueError('UTF-16 range out of bounds')
    try:
        prefix = encoded[:start * 2].decode('utf-16-le', errors='strict')
        value = encoded[start * 2:end * 2].decode('utf-16-le', errors='strict')
        suffix = encoded[end * 2:].decode('utf-16-le', errors='strict')
    except UnicodeDecodeError as exc:
        raise ValueError('UTF-16 range splits a surrogate pair') from exc
    def unsafe_boundary(left: str, right: str) -> bool:
        return bool(left and right and (unicodedata.category(right[0]).startswith('M') or left[-1] == '\u200d' or right[0] == '\u200d' or '\U0001f3fb' <= right[0] <= '\U0001f3ff' or ('\U0001f1e6' <= left[-1] <= '\U0001f1ff' and '\U0001f1e6' <= right[0] <= '\U0001f1ff') or '\U000e0020' <= right[0] <= '\U000e007f' or '\u1160' <= right[0] <= '\u11ff'))
    if unsafe_boundary(prefix, value) or unsafe_boundary(value, suffix):
        raise ValueError('UTF-16 range splits a combining sequence')
    return value


def bind_claims(answer: str, candidates: list[dict[str, Any]], answer_version: str) -> list[dict[str, Any]]:
    utf16_length(answer)
    claims: list[dict[str, Any]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        text = candidate.get('text')
        if not isinstance(text, str) or not text.strip():
            continue
        if 'start' in candidate or 'end' in candidate:
            start, end = candidate.get('start'), candidate.get('end')
            if not isinstance(start, int) or isinstance(start, bool) or not isinstance(end, int) or isinstance(end, bool):
                continue
            try:
                if utf16_slice(answer, start, end) != text:
                    continue
            except (ValueError, UnicodeError):
                continue
        else:
            index = answer.find(text)
            if index < 0 or answer.find(text, index + 1) >= 0:
                continue
            start = utf16_length(answer[:index])
            end = start + utf16_length(text)
            try:
                utf16_slice(answer, start, end)
            except ValueError:
                continue
        encoded = answer.encode('utf-16-le', errors='strict')
        prefix = encoded[:start * 2].decode('utf-16-le', errors='strict').rstrip(' \t\r')
        suffix = encoded[end * 2:].decode('utf-16-le', errors='strict').lstrip(' \t\r')
        if prefix and prefix[-1] not in '。！？.!?\n':
            continue
        if suffix and not text.rstrip().endswith(('。', '！', '？', '.', '!', '?')) and suffix[0] not in '。！？.!?\n':
            continue
        if prefix.endswith('.') and len(prefix) > 1 and prefix[-2].isdigit() and text[0].isdigit():
            continue
        if len(suffix) > 1 and suffix[0] == '.' and suffix[1].isdigit() and text[-1].isdigit():
            continue
        if any(start < item['end'] and end > item['start'] for item in claims):
            continue
        claims.append({'id': hash_evidence_payload([answer_version, start, end]), 'start': start, 'end': end, 'original': text})
        if len(claims) == 5:
            break
    return sorted(claims, key=lambda item: item['start'])


def build_review_snapshot(db: Session, user_id: int, conversation_id: int, message_id: int) -> dict[str, Any]:
    user = db.query(User).filter_by(id=user_id, is_active=True).with_for_update().populate_existing().one_or_none()
    conversation = (db.query(Conversation).filter_by(id=conversation_id, user_id=user_id, deleted_at=None)
                    .with_for_update().populate_existing().one_or_none())
    if user is None or conversation is None or conversation.workspace_id is None:
        raise HTTPException(status_code=404, detail='Conversation not available')
    if user.is_guest:
        from app.services.guest_access_service import check_guest_expiry
        check_guest_expiry(user)
    workspace = (db.query(ResearchWorkspace).filter_by(id=conversation.workspace_id, status='active')
                 .with_for_update().populate_existing().one_or_none())
    message = (db.query(Message).filter_by(id=message_id, conversation_id=conversation.id, role='assistant')
               .with_for_update().populate_existing().one_or_none())
    if workspace is None or message is None:
        raise HTTPException(status_code=404, detail='Message not available')
    if workspace.owner_user_id != user_id and not (workspace.is_sample and workspace.owner_user_id is None):
        raise HTTPException(status_code=404, detail='Workspace not available')
    if user.is_guest:
        from app.core.config import settings
        if not workspace.is_sample or workspace.owner_user_id is not None or workspace.key != settings.GUEST_SAMPLE_WORKSPACE_KEY:
            raise HTTPException(status_code=404, detail='Workspace not available')
    if not message.generation_completed or not message.content.strip():
        raise HTTPException(status_code=409, detail='Message completion cannot be verified')
    citations = (message.meta or {}).get('citations')
    if not isinstance(citations, list) or not citations:
        raise HTTPException(status_code=409, detail='No accessible evidence to review')
    identities = []
    for citation in citations:
        if not isinstance(citation, dict):
            raise HTTPException(status_code=404, detail='Evidence not available')
        doc_id, index = citation.get('document_id'), citation.get('chunk_index')
        if not isinstance(doc_id, int) or isinstance(doc_id, bool) or not isinstance(index, int) or isinstance(index, bool):
            raise HTTPException(status_code=404, detail='Evidence not available')
        identities.append((doc_id, index))
    docs: dict[int, Document] = {}
    chunks: dict[tuple[int, int], DocumentChunk] = {}
    for doc_id in sorted({key[0] for key in identities}):
        doc = db.query(Document).filter_by(id=doc_id).with_for_update().populate_existing().one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail='Evidence not available')
        if doc.evidence_mutating:
            raise HTTPException(status_code=409, detail='Evidence mutation in progress or unconfirmed')
        if doc.owner_user_id != user.id and not (workspace.is_sample and workspace.owner_user_id is None):
            raise HTTPException(status_code=404, detail='Evidence not available')
        docs[doc_id] = doc
    for key in sorted(set(identities)):
        chunk = (db.query(DocumentChunk).filter_by(document_id=key[0], chunk_index=key[1])
                 .with_for_update().populate_existing().one_or_none())
        if chunk is None:
            raise HTTPException(status_code=404, detail='Evidence not available')
        chunks[key] = chunk
    sources: list[dict[str, Any]] = []
    snapshot_sources: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for citation, key in zip(citations, identities):
        if not citation_is_accessible(db, user, conversation, citation):
            raise HTTPException(status_code=404, detail='Evidence not available')
        if key in seen:
            continue
        seen.add(key)
        document, chunk = docs[key[0]], chunks[key]
        source_id = hash_evidence_payload([message.id, document.id, chunk.chunk_index, chunk.vector_id])
        excerpt = citation.get('snippet') or citation.get('content')
        location = citation.get('section_label')
        if citation.get('page_start') is not None:
            location = f"第 {citation['page_start']} 页" + (f' · {location}' if location else '')
        sources.append({'id': source_id, 'title': document.filename or '研究资料', 'excerpt': excerpt, 'location': location})
        snapshot_sources.append({'id': source_id, 'document': document.id, 'chunk': chunk.chunk_index,
                                 'vector': chunk.vector_id, 'content': chunk.content, 'visibility': document.visibility,
                                 'owner': document.owner_user_id, 'team': document.team_value, 'collection': document.collection,
                                 'status': document.status, 'filename': document.filename, 'document_meta': document.meta,
                                 'chunk_meta': chunk.meta, 'citation': citation})
    try:
        version = hash_evidence_payload([message.id, message.content])
        snapshot = hash_evidence_payload({'user': [user.id, user.role, user.team_value, user.is_guest],
                          'workspace': [workspace.id, workspace.key, workspace.status, workspace.owner_user_id, workspace.collection, workspace.is_sample],
                          'message': version, 'claim_support': (message.meta or {}).get('claim_support'), 'sources': snapshot_sources})
        candidates = (message.meta or {}).get('claim_support') or []
        if not isinstance(candidates, list):
            candidates = []
        claims = bind_claims(message.content, candidates, version)
    except (UnicodeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail='Message or evidence cannot be bound') from exc
    return {'answer': {'id': str(message.id), 'version': version, 'text': message.content, 'evidenceSnapshotId': snapshot},
            'claims': claims, 'sources': sources}
