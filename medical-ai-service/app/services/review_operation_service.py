from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Conversation, ReviewOperation, User
from app.db.session import SessionLocal
from app.services.evidence_binding_service import hash_evidence_payload, build_review_snapshot

ReviewExecutor = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
REASONS = {'supported': '所列资料支持该结论。', 'contradicted': '所列资料与该结论存在矛盾。', 'insufficient': '所列资料不足以核对该结论。'}


def _locked_operation(db: Session, user_id: int, operation_id: str) -> ReviewOperation | None:
    return (db.query(ReviewOperation).filter_by(user_id=user_id, operation_id=operation_id)
            .with_for_update().populate_existing().one_or_none())


def _public(op: ReviewOperation, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    result = {'operation_id': op.operation_id, 'state': op.state, 'attempt_id': op.attempt_id,
              'upstream_unknown': op.upstream_unknown, 'error_code': op.error_code}
    if op.state == 'complete' and snapshot is not None:
        claims = {claim['id']: claim for claim in snapshot['claims']}
        stored = (op.result or {}).get('claims') or []
        restored = [{**row, 'original': claims[row['claimId']]['original'], 'checkedText': claims[row['claimId']]['original']}
                    for row in stored if row.get('claimId') in claims]
        if len(restored) != len(snapshot['claims']):
            raise HTTPException(status_code=409, detail='Review result cannot be rebound')
        result.update({'answer': snapshot['answer'], 'claims': snapshot['claims'], 'sources': snapshot['sources'],
                       'result': {'answerId': snapshot['answer']['id'], 'answerVersion': snapshot['answer']['version'],
                                  'evidenceSnapshotId': snapshot['answer']['evidenceSnapshotId'],
                                  'requestId': op.operation_id, 'claims': restored}})
    return result


def start_review(db: Session, user_id: int, conversation_id: int, message_id: int, operation_id: str) -> tuple[dict[str, Any], dict[str, Any] | None, int | None]:
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', operation_id):
        raise HTTPException(status_code=422, detail='Invalid operation ID')
    snapshot = build_review_snapshot(db, user_id, conversation_id, message_id)
    if not snapshot['claims']:
        raise HTTPException(status_code=409, detail='No reliably bound claims')
    from app.core.config import settings
    if len(snapshot['answer']['text']) + sum(len(s['excerpt']) for s in snapshot['sources']) > settings.REVIEW_MAX_INPUT_CHARS:
        raise HTTPException(status_code=413, detail='Review input exceeds configured limit')
    fingerprint = hash_evidence_payload([conversation_id, message_id, snapshot['answer']['version'], snapshot['answer']['evidenceSnapshotId']])
    current = _locked_operation(db, user_id, operation_id)
    if current is not None and current.fingerprint != fingerprint:
        raise HTTPException(status_code=409, detail='Operation ID does not match current input')
    if current is not None and (current.state in {'running', 'complete'} or current.upstream_unknown):
        result = _public(current, snapshot if current.state == 'complete' else None)
        db.commit()
        return result, None, None
    busy = (db.query(ReviewOperation).filter_by(user_id=user_id, message_id=message_id, upstream_unknown=True)
            .with_for_update().populate_existing().first())
    if busy is not None:
        raise HTTPException(status_code=409, detail='Prior review upstream is still running or unknown')
    user = db.get(User, user_id)
    if user is not None and user.is_guest:
        from app.core.config import settings
        from app.services.guest_access_service import guest_error
        guest_busy = db.query(ReviewOperation).filter_by(user_id=user_id, upstream_unknown=True).first()
        if guest_busy is not None:
            raise guest_error('GUEST_CONCURRENCY', '请等待当前核对完成。', 429)
        if user.guest_generations >= settings.GUEST_GENERATION_LIMIT:
            raise guest_error('GUEST_LIMIT', '游客体验次数已用完，请登录。', 429)
        user.guest_generations += 1
    attempt = uuid.uuid4().hex
    if current is None:
        current = ReviewOperation(user_id=user_id, conversation_id=conversation_id, message_id=message_id,
                                  operation_id=operation_id, fingerprint=fingerprint,
                                  answer_version=snapshot['answer']['version'], snapshot_id=snapshot['answer']['evidenceSnapshotId'],
                                  state='running', attempt_id=attempt, upstream_unknown=True)
        db.add(current)
        db.flush()
    else:
        current.state, current.attempt_id, current.upstream_unknown = 'running', attempt, True
        current.result, current.error_code = None, None
    op_id = current.id
    result = _public(current)
    db.commit()
    return result, snapshot, op_id


def get_review(db: Session, user_id: int, conversation_id: int, message_id: int, operation_id: str) -> dict[str, Any]:
    snapshot = build_review_snapshot(db, user_id, conversation_id, message_id)
    op = _locked_operation(db, user_id, operation_id)
    if op is None or op.conversation_id != conversation_id or op.message_id != message_id:
        raise HTTPException(status_code=404, detail='Review not found')
    if op.answer_version != snapshot['answer']['version'] or op.snapshot_id != snapshot['answer']['evidenceSnapshotId']:
        raise HTTPException(status_code=409, detail='Review evidence changed')
    result = _public(op, snapshot)
    db.commit()
    return result


def stop_review(db: Session, user_id: int, conversation_id: int, message_id: int, operation_id: str, attempt_id: str) -> dict[str, Any]:
    user = db.query(User).filter_by(id=user_id, is_active=True).with_for_update().populate_existing().one_or_none()
    conversation = (db.query(Conversation).filter_by(id=conversation_id, user_id=user_id, deleted_at=None)
                    .with_for_update().populate_existing().one_or_none())
    if user is None or conversation is None:
        raise HTTPException(status_code=404, detail='Review not found')
    op = _locked_operation(db, user_id, operation_id)
    if op is None or op.conversation_id != conversation_id or op.message_id != message_id:
        raise HTTPException(status_code=404, detail='Review not found')
    if op.attempt_id != attempt_id:
        raise HTTPException(status_code=409, detail='Review attempt has been superseded')
    if op.state == 'running':
        op.state, op.error_code = 'interrupted', 'STOPPED'
    result = _public(op)
    db.commit()
    return result


def _validate_result(output: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    from app.core.config import settings
    if not isinstance(output, dict) or set(output) != {'claims'} or not isinstance(output.get('claims'), list):
        raise ValueError('Invalid result')
    try:
        if len(json.dumps(output, ensure_ascii=False)) > settings.REVIEW_MAX_OUTPUT_CHARS:
            raise ValueError('Result exceeds configured limit')
    except (TypeError, UnicodeError) as exc:
        raise ValueError('Invalid result encoding') from exc
    claims = snapshot['claims']
    sources = {s['id'] for s in snapshot['sources']}
    rows = output['claims']
    if len(rows) != len(claims):
        raise ValueError('Missing result items')
    by_id = {c['id']: c for c in claims}
    seen: set[str] = set()
    validated = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'claim_id', 'support', 'source_ids'} or not isinstance(row.get('claim_id'), str):
            raise ValueError('Invalid claim')
        key, support, ids = row['claim_id'], row.get('support'), row.get('source_ids')
        if key not in by_id or key in seen or support not in REASONS or not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
            raise ValueError('Invalid claim binding')
        if len(set(ids)) != len(ids) or not set(ids).issubset(sources) or (support != 'insufficient' and not ids):
            raise ValueError('Invalid evidence binding')
        seen.add(key)
        validated.append({'claimId': key, 'original': by_id[key]['original'], 'checkedText': by_id[key]['original'],
                          'start': by_id[key]['start'], 'end': by_id[key]['end'], 'support': support,
                          'reason': REASONS[support], 'sourceIds': ids})
    # Original claim text is rehydrated on authorized read, never persisted in the operation.
    return {'claims': [{k: v for k, v in row.items() if k not in {'original', 'checkedText'}} for row in validated]}


def _settle(db: Session, op_id: int, attempt_id: str, *, output: Any = None, snapshot: dict[str, Any] | None = None, error: str | None = None, unknown: bool = False) -> None:
    original = db.get(ReviewOperation, op_id)
    if original is None:
        return
    uid, cid, mid = original.user_id, original.conversation_id, original.message_id
    db.rollback()
    try:
        current_snapshot = build_review_snapshot(db, uid, cid, mid)
        op = db.query(ReviewOperation).filter_by(id=op_id).with_for_update().populate_existing().one_or_none()
        if op is None or op.attempt_id != attempt_id:
            db.rollback()
            return
        if op.state == 'running':
            if error:
                op.state, op.error_code = 'failed', error
            elif snapshot is None or snapshot['answer']['version'] != current_snapshot['answer']['version'] or snapshot['answer']['evidenceSnapshotId'] != current_snapshot['answer']['evidenceSnapshotId']:
                op.state, op.error_code = 'failed', 'EVIDENCE_CHANGED'
            else:
                try:
                    op.result = _validate_result(output, current_snapshot)
                    op.state, op.error_code = 'complete', None
                except (ValueError, TypeError):
                    op.state, op.error_code = 'failed', 'INVALID_RESULT'
        op.upstream_unknown = unknown
        db.commit()
    except HTTPException:
        db.rollback()
        # No protected data is returned or stored when authorization has changed.
        user = db.query(User).filter_by(id=uid).with_for_update().populate_existing().one_or_none()
        if user is None:
            db.rollback()
            return
        op = db.query(ReviewOperation).filter_by(id=op_id).with_for_update().populate_existing().one_or_none()
        if op is not None and op.attempt_id == attempt_id:
            if op.state == 'running':
                op.state, op.error_code = 'failed', 'EVIDENCE_UNAVAILABLE'
            op.upstream_unknown = unknown
            db.commit()
        else:
            db.rollback()


def _claim_for_execution(op_id: int, attempt_id: str, snapshot: dict[str, Any]) -> bool:
    with SessionLocal() as db:
        initial = db.get(ReviewOperation, op_id)
        if initial is None:
            return False
        uid, cid, mid = initial.user_id, initial.conversation_id, initial.message_id
        db.rollback()
        try:
            before_send = build_review_snapshot(db, uid, cid, mid)
        except HTTPException:
            db.rollback()
            _settle(db, op_id, attempt_id, error='EVIDENCE_UNAVAILABLE')
            return False
        op = db.query(ReviewOperation).filter_by(id=op_id).with_for_update().populate_existing().one_or_none()
        if op is None or op.attempt_id != attempt_id:
            db.rollback()
            return False
        if op.state != 'running':
            op.upstream_unknown = False
            db.commit()
            return False
        if before_send['answer']['version'] != snapshot['answer']['version'] or before_send['answer']['evidenceSnapshotId'] != snapshot['answer']['evidenceSnapshotId']:
            op.state, op.error_code, op.upstream_unknown = 'failed', 'EVIDENCE_CHANGED', False
            db.commit()
            return False
        db.commit()
        return True


def _settle_in_session(op_id: int, attempt_id: str, **kwargs: Any) -> None:
    with SessionLocal() as db:
        _settle(db, op_id, attempt_id, **kwargs)


async def run_review_attempt(op_id: int, attempt_id: str, snapshot: dict[str, Any], executor: ReviewExecutor, timeout: float) -> None:
    if not await asyncio.to_thread(_claim_for_execution, op_id, attempt_id, snapshot):
        return
    task = asyncio.ensure_future(executor(snapshot))
    try:
        output = await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except asyncio.TimeoutError:
        await asyncio.to_thread(_settle_in_session, op_id, attempt_id, error='TIMEOUT', unknown=True)
        try:
            await task
        except Exception:
            pass
        await asyncio.to_thread(_settle_in_session, op_id, attempt_id, error='TIMEOUT', unknown=False)
    except Exception:
        await asyncio.to_thread(_settle_in_session, op_id, attempt_id, error='EXECUTOR_FAILED', unknown=False)
    else:
        await asyncio.to_thread(_settle_in_session, op_id, attempt_id, output=output, snapshot=snapshot, unknown=False)
