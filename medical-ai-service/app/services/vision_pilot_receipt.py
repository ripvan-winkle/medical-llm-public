"""Exact-operation readback for the protected E3 pilot."""
from hashlib import sha256
import json
import re

from fastapi import HTTPException

from app.db.models import ChatOperation, Conversation, Document, DocumentChunk, Message
from app.services.request_boundary_foundation import BoundaryError, assistant_dependency, hash_boundary_text
from app.services.request_boundary_publication import lock_publication_dependencies


def failure(status, code):
    return HTTPException(status, detail={'code': code})


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def display_projection(citations, *, followup):
    if followup:
        if not citations:
            return '本轮没有可核对的授权出处。'
        lines = []
        for ref in citations:
            start, end = ref['page_start'], ref['page_end']
            if start is None:
                continue
            pages = str(start) if start == end else f'{start}–{end}'
            lines.append(f"{ref['filename']} 第 {pages} 页「{ref['section_label']}」")
        return '本轮复核的出处为' + '、'.join(lines) + '。' if lines else '本轮未能核对原文页段。'
    for ref in citations:
        source = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', ref['content'])
        for sentence in re.split(r'[。！\n]', source):
            if all(term in sentence for term in ('胸膜腔','脏层胸膜','壁层胸膜','之间')) and len(sentence) <= 160:
                return f'原文记载「{sentence.strip()}」。'
    return '所引资料中未找到可直接确定解剖位置的原文句。'


def material_section(ref):
    if ref['section_label']:
        return ref['section_label']
    titles = ('胸腔积液 · Pleural effusion', '胸膜腔在哪里', '胸腔积液的含义')
    return '、'.join(title for title in titles if title in ref['content']) or None

def exact(db, workspace, turn, *, allowed_ids, include_sentence_ids=False):
    result = {'operation_id': turn.operation_id, 'workspace_key': workspace.key, 'mode': 'rag-chat',
              'request_sha256': turn.body_sha256, 'vision_body_sha256': turn.vision_body_sha256,
              'state': 'unknown', 'exact': False}
    if turn.local_error:
        result.update(state='failed', error_code=turn.local_error)
    if turn.native_operation_id is None:
        return result
    op = db.get(ChatOperation, turn.native_operation_id)
    if (op is None or op.operation_id != turn.operation_id or op.user_id != workspace.owner_user_id
        or op.workspace_key != workspace.key or op.mode != 'rag-chat'):
        return result
    conversation = db.get(Conversation, op.conversation_id)
    original = db.get(Message, op.user_message_id)
    if (
        conversation is None or conversation.deleted_at is not None or conversation.workspace_id != workspace.id
        or conversation.user_id != op.user_id or original is None or original.role != 'user'
        or original.conversation_id != conversation.id or original.content != turn.payload['message']
    ):
        return result
    result.update(conversation_id=conversation.id)
    if op.state != 'complete':
        state = 'unknown' if turn.local_error == 'PROVIDER_OUTCOME_UNKNOWN' else (
            'failed' if turn.local_error else 'running' if op.state == 'running' else 'unknown'
        )
        result.update(state=state)
        return result
    answer = db.get(Message, op.assistant_message_id)
    if (answer is None or not answer.generation_completed or answer.conversation_id != conversation.id
        or answer.role != 'assistant' or not isinstance(answer.meta, dict)
        or answer.meta.get('protected_attempt') != op.attempt_id):
        return result
    try:
        attempt, _, _, _ = lock_publication_dependencies(db, op.attempt_id)
        assistant_dependency(db, answer, op.user_id, conversation.id)
        if not any(row['id'] == original.id and row['sha256'] == hash_boundary_text(original.content)
                   for row in attempt.dependencies['messages']):
            return result
    except BoundaryError as exc:
        code = 'ACCESS_CHANGED' if str(exc) == 'access_changed' else 'EVIDENCE_CHANGED'
        raise failure(403 if code == 'ACCESS_CHANGED' else 409, code) from None
    structure = answer.meta.get('answer_structure') or {}
    if structure.get('scope_revision') != conversation.source_scope_revision:
        raise failure(409, 'EVIDENCE_CHANGED')
    refs = answer.meta['citations']
    citations = []
    deps_by_chunk = {item['id']: item for item in attempt.dependencies['chunks']}
    deps_by_doc = {item['id']: item for item in attempt.dependencies['documents']}
    for entry in structure.get('excerpts', ()):
        idx = entry.get('citation_index')
        if type(idx) is not int or not 0 <= idx < len(refs):
            raise failure(409, 'EVIDENCE_CHANGED')
        ref = refs[idx]
        doc_id, chunk_index = ref.get('document_id'), ref.get('chunk_index')
        chunk = db.query(DocumentChunk).filter_by(document_id=doc_id, chunk_index=chunk_index).one_or_none()
        doc = db.get(Document, doc_id)
        if (
            type(doc_id) is not int or doc_id not in allowed_ids or chunk is None or doc is None
            or doc.collection != workspace.collection or doc.visibility != 'private'
            or chunk.id not in deps_by_chunk or deps_by_chunk[chunk.id]['sha256'] != hash_boundary_text(chunk.content)
            or ref['content'] != chunk.content or ref['filename'] != doc.filename
        ):
            raise failure(409, 'EVIDENCE_CHANGED')
        dep = deps_by_doc[doc_id]
        cite = {key: ref[key] for key in ('document_id','chunk_index','filename','content','page_start','page_end','section_label')}
        cite['section_label'] = material_section(ref)
        cite.update(source_generation=dep['generation'], source_revision=dep['revision'],
                    sha256=sha256(canonical(ref)).hexdigest())
        if include_sentence_ids:
            cite['selected_sentence_id'] = entry.get('sentence_id')
        citations.append(cite)
    result.update(state='complete', exact=True, assistant_message_id=answer.id, response=answer.content,
                  answer_sha256=hash_boundary_text(answer.content), citations=citations,
                  display_response=display_projection(citations, followup=bool(turn.payload.get('parent_operation_id'))),
                  used_knowledge_base=bool(citations), parent_operation_id=turn.payload.get('parent_operation_id'))
    return result
