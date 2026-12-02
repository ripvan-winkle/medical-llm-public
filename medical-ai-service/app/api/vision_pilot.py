"""Private, opt-in Vision E3 application. Native routes are never mounted."""
from __future__ import annotations

import hmac
from hashlib import sha256
import json
import re
from pathlib import Path
import time
from types import SimpleNamespace
from uuid import UUID

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from app.api.v1.docs import upload_pdf_document
from app.db.models import Document, DocumentChunk, ResearchWorkspace, User
from app.db.models.vision_pilot import VisionPilotTurn
from app.schemas.chat import ChatRequest
from app.services import protected_rag_runtime as runtime
from app.services.protected_rag_candidates import local_candidates
from app.services.request_boundary_foundation import RequestedChunk, hash_boundary_text, hash_chunk_location
from app.services.vision_pilot_receipt import exact, failure

DEFINITION = '胸腔积液中的液体积在哪里？'
SOURCE = '上轮定义出自哪一段？'
NO_HIT = '石英振荡器的标称频率是多少？'


class Submit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    message: str
    workspace_key: str
    operation_id: UUID
    conversation_id: int | None = Field(default=None, gt=0)
    parent_operation_id: UUID | None = None


class Locate(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    document_id: int = Field(gt=0)
    chunk_index: int = Field(ge=0)
    assistant_message_id: int = Field(gt=0)


def bearer(request):
    return request.headers.get('authorization', '').removeprefix('Bearer ')


def auth(request, secrets_path, channel, *, body=b''):
    keys = json.loads(secrets_path.read_text())
    expected = keys.get(channel)
    if (not expected or time.time() >= keys['expires_at'] or
        not hmac.compare_digest(bearer(request).encode(), expected.encode())):
        raise failure(403, 'ACCESS_CHANGED')
    if channel != 'query':
        return None
    try:
        actor = str(UUID(request.headers['x-vision-actor']))
        run = str(UUID(request.headers['x-vision-run']))
        binding = request.headers['x-vision-binding']
        if not re.fullmatch(r'[0-9a-f]{64}', binding):
            raise ValueError
        stamp = request.headers['x-vision-time']
        if not stamp.isdecimal() or abs(time.time() - int(stamp)) > 60:
            raise ValueError
        message = '\n'.join((request.method, request.url.path, actor, run, binding, stamp, sha256(body).hexdigest()))
        digest = hmac.new(bytes.fromhex(keys['actor_signing']), message.encode(), 'sha256').hexdigest()
        if not hmac.compare_digest(digest, request.headers['x-vision-signature']):
            raise ValueError
    except (KeyError, ValueError, TypeError):
        raise failure(403, 'ACCESS_CHANGED') from None
    return actor, run, binding


def create_vision_app(sessions, *, workspace_id, secrets_path, materials, rag_service):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    prefix = '/api/v1'
    keyring = Path(secrets_path)

    def workspace(db):
        item = db.get(ResearchWorkspace, workspace_id)
        user = db.get(User, item.owner_user_id) if item and item.owner_user_id else None
        if item is None or item.status != 'active' or item.is_sample or not user or not user.is_active or user.is_guest:
            raise failure(403, 'ACCESS_CHANGED')
        return item, user

    def documents(db, ws, owner):
        return {doc.id for doc in db.query(Document).filter_by(collection=ws.collection,
                owner_user_id=owner.id, visibility='private').all() if doc.filename in materials}

    def authorized_turn(db, operation_id, identity):
        turn = db.get(VisionPilotTurn, str(operation_id))
        if turn is None or (turn.actor, turn.run_id, turn.vision_body_sha256, turn.workspace_id) != (*identity, workspace_id):
            raise failure(404, 'OPERATION_NOT_FOUND')
        return turn

    @app.get(prefix + '/vision-e3/access')
    async def access(request: Request):
        auth(request, keyring, 'query')
        with sessions() as db:
            ws, user = workspace(db)
            return {'workspace_key': ws.key, 'allowed_documents': sorted(documents(db, ws, user)),
                    'protocol': 'vision-e3-v1'}

    @app.post(prefix + '/upload-pdf')
    async def upload(request: Request, file: UploadFile = File(...)):
        auth(request, keyring, 'import')
        payload = await file.read(1024 * 1024 + 1)
        if materials.get(file.filename) != sha256(payload).hexdigest() or len(payload) > 1024 * 1024:
            raise failure(403, 'ACCESS_CHANGED')
        await file.seek(0)
        with sessions() as db:
            ws, user = workspace(db)
            result = await upload_pdf_document(file=file, visibility='private', workspace_key=ws.key,
                operation_id='vision-' + sha256(payload).hexdigest()[:48], current_user=user, db=db)
            row = result['document']
            return {'document_id': row.id, 'filename': row.filename, 'generation': row.source_generation,
                    'revision': row.authorization_revision, 'collection': ws.collection,
                    'chunks': [{'chunk_index': chunk.chunk_index, 'metadata': chunk.meta} for chunk in result['chunks']]}

    @app.post(prefix + '/rag-chat')
    async def ask(payload: Submit, request: Request):
        raw = await request.body()
        identity = auth(request, keyring, 'query', body=raw)
        operation = str(payload.operation_id)
        digest = sha256(raw).hexdigest()
        if payload.message not in {DEFINITION, SOURCE, NO_HIT}:
            raise failure(422, 'UNSUPPORTED_PILOT_QUESTION')
        followup = payload.message == SOURCE
        if followup != bool(payload.parent_operation_id and payload.conversation_id) or (
            not followup and (payload.parent_operation_id or payload.conversation_id)
        ):
            raise failure(422, 'INVALID_PARENT')
        with sessions() as db:
            ws, user = workspace(db)
            if ws.key != payload.workspace_key:
                raise failure(403, 'ACCESS_CHANGED')
            allowed = documents(db, ws, user)
            old = db.get(VisionPilotTurn, operation)
            if old:
                authorized_turn(db, payload.operation_id, identity)
                if old.body_sha256 != digest:
                    raise failure(409, 'OPERATION_BODY_CHANGED')
                raise failure(409, 'OPERATION_ALREADY_CLAIMED')
            pinned, fixed = None, None
            if followup:
                parent = authorized_turn(db, payload.parent_operation_id, identity)
                proof = exact(db, ws, parent, allowed_ids=allowed)
                if (not proof['exact'] or proof.get('conversation_id') != payload.conversation_id
                    or not proof['citations'] or parent.payload['message'] != DEFINITION):
                    raise failure(409, 'INVALID_PARENT')
                pinned_list, fixed_list = [], []
                for ref in proof['citations']:
                    chunk = db.query(DocumentChunk).filter_by(document_id=ref['document_id'],
                            chunk_index=ref['chunk_index']).one()
                    pinned_list.append(RequestedChunk(chunk.document_id, chunk.id, ref['source_generation'],
                        ref['source_revision'], hash_boundary_text(chunk.content), hash_chunk_location(chunk.meta)))
                    fixed_list.append(SimpleNamespace(document_id=chunk.document_id, vector_id=chunk.vector_id))
                pinned, fixed = tuple(pinned_list), tuple(fixed_list)
            row = VisionPilotTurn(operation_id=operation, actor=identity[0], run_id=identity[1], workspace_id=ws.id,
                                  body_sha256=digest, vision_body_sha256=identity[2], payload=payload.model_dump(mode='json'))
            db.add(row)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                other = authorized_turn(db, payload.operation_id, identity)
                if other.body_sha256 != digest:
                    raise failure(409, 'OPERATION_BODY_CHANGED') from None
                raise failure(409, 'OPERATION_ALREADY_CLAIMED') from None
            ctx = runtime.prepare(ChatRequest(message=payload.message, workspace_key=ws.key,
                conversation_id=payload.conversation_id, operation_id=operation), user, db)
            row.native_operation_id = ctx.operation_id
            db.commit()
        async def retrieve(service, question, **kwargs):
            if fixed is not None:
                return fixed
            candidates = await local_candidates(service, question, **kwargs)
            return [item for item in candidates if item.document_id in allowed]
        ctx.candidate_provider = retrieve
        ctx.pinned_chunks = pinned
        def reauthorize() -> None:
            auth(request, keyring, 'query', body=raw)

        ctx.authorization_guard = reauthorize
        try:
            await runtime.sync_answer(ctx, rag_service)
        except HTTPException as exc:
            code = exc.detail.get('code') if isinstance(exc.detail, dict) else None
            with sessions.begin() as db:
                authorized_turn(db, payload.operation_id, identity).local_error = code or 'UPSTREAM_UNAVAILABLE'
            if code == 'PROVIDER_OUTCOME_UNKNOWN':
                raise failure(409, code) from None
            raise
        auth(request, keyring, 'query', body=raw)
        with sessions() as db:
            ws, user = workspace(db)
            result = exact(db, ws, authorized_turn(db, payload.operation_id, identity),
                           allowed_ids=documents(db, ws, user))
            if not result['exact']:
                raise failure(409, 'PROVIDER_OUTCOME_UNKNOWN')
            return result

    @app.get(prefix + '/chat-operations/{operation_id}')
    async def get_status(operation_id: UUID, request: Request):
        identity = auth(request, keyring, 'query')
        with sessions() as db:
            ws, user = workspace(db)
            return exact(db, ws, authorized_turn(db, operation_id, identity), allowed_ids=documents(db, ws, user))

    @app.post(prefix + '/vision-e3/operations/{operation_id}/citations/verify')
    async def verify(operation_id: UUID, payload: Locate, request: Request):
        identity = auth(request, keyring, 'query', body=await request.body())
        with sessions() as db:
            ws, user = workspace(db)
            receipt = exact(db, ws, authorized_turn(db, operation_id, identity), allowed_ids=documents(db, ws, user))
            if not receipt['exact'] or receipt['assistant_message_id'] != payload.assistant_message_id:
                raise failure(409, 'EVIDENCE_CHANGED')
            for cite in receipt['citations']:
                if (cite['document_id'], cite['chunk_index']) == (payload.document_id, payload.chunk_index):
                    return cite
            raise failure(409, 'EVIDENCE_CHANGED')

    return app
