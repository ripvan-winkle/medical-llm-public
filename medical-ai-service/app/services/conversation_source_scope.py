"""Explicit, revision-bound selection of visible conversation sources."""

import re

from app.services.workspace_access import (
    can_access_workspace, is_teaching_workspace, permitted_teaching_document, teaching_document_clause,
)

from fastapi import HTTPException
from sqlalchemy import and_, or_

from app.common.chat_modes import MEMBER_CHAT_MODE
from app.db.models import ChatOperation, Conversation, Document, DocumentChunk, Message, ResearchWorkspace, User
from app.services.request_boundary_foundation import BoundaryError, lock_boundary_row


def normalize_scope_expression(question):
    return question.strip().rstrip('？?。.!！').strip()


_TARGET = re.compile(r'第一项|第1项|前面那项|前一项|第二项|第2项|后面那项|后一项|第三项|第3项|人体|人类|小鼠|动物')
_NEGATIVE = re.compile(r'不(?:要|再|必)?(?:看|讨论|分析|考虑)|排除|不沿用|不再|去掉|放下|忽略|除了?')
_REFERENCE = re.compile(r'^(?:请(?:问|说明|说说)?|关于)?(?:它|其|该研究|这项|这一项|那项|这篇|那篇|该项|这份资料)')
_CORRECTION = re.compile(r'改为|改成|换成|转为|这次|而是|[,，；;]\s*是(?!什么)')
_SCOPE_CONTROL = re.compile(r'(?:只|仅)(?:讨论|分析|考虑|看|关注|研究|查询)|排除|不(?:再|要)?(?:看|讨论|分析|考虑|沿用)|取消.*(?:范围|限制)|改为|改成|换成|转为')
_OTHER_REFERENCE = re.compile(r'另一(?:篇|项|个|份)|其他(?:研究|资料|文献)|另(?:一)?(?:篇|项|份)')


def _valid_study(item):
    return (isinstance(item, dict) and {'document_id', 'study_type'} <= set(item)
            and set(item) <= {'document_id', 'study_type', 'species'}
            and type(item['document_id']) is int and item['document_id'] > 0
            and item['study_type'] in {'human', 'animal', 'other'}
            and ('species' not in item or (item['study_type'] == 'animal'
                 and item['species'] in {'mouse', 'unknown'})))


def resolve_study_intent(question, studies, selected_ids, active_ids):
    """Resolve bounded references against confirmed studies, or require clarification."""
    expression = normalize_scope_expression(question)
    corrected = _CORRECTION.split(expression)
    if len(corrected) > 1:
        if _TARGET.search(corrected[-1]):
            expression = corrected[-1]
        elif _TARGET.search(expression) or re.search(r'取消.*(?:范围|限制)|改为|改成|换成|转为', expression):
            raise BoundaryError('clarification_required')
    if re.search(r'不只|不仅', expression):
        raise BoundaryError('clarification_required')
    matches = []
    for clause in re.split(r'[，,；;。.!！？?]', expression):
        previous_end = 0
        for match in _TARGET.finditer(clause):
            before, after = clause[previous_end:match.start()], clause[match.end():]
            negative = bool(_NEGATIVE.search(before) or re.match(r'(?:研究|实验|试验|那项|范围)*(?:先)?(?:放下|排除|不看|以外|之外)', after))
            matches.append((match.group(), negative))
            previous_end = match.end()
    if not matches:
        if (_SCOPE_CONTROL.search(expression) or _OTHER_REFERENCE.search(expression)
            or _REFERENCE.search(expression) and len(active_ids or selected_ids) != 1):
            raise BoundaryError('clarification_required')
        return None
    if not studies:
        raise BoundaryError('clarification_required')
    all_ids = {item['document_id'] for item in studies}
    positives, negatives = [], []
    for target, negative in matches:
        if target in ('第一项', '第1项', '前面那项', '前一项'):
            ids = {studies[0]['document_id']} if studies else set()
        elif target in ('第二项', '第2项'):
            ids = {studies[1]['document_id']} if len(studies) >= 2 else set()
        elif target in ('后面那项', '后一项'):
            ids = {studies[1]['document_id']} if len(studies) == 2 else set()
        elif target in ('第三项', '第3项'):
            ids = {studies[2]['document_id']} if len(studies) >= 3 else set()
        elif target == '小鼠':
            if any(item['study_type'] == 'animal' and item.get('species', 'unknown') == 'unknown' for item in studies):
                raise BoundaryError('clarification_required')
            ids = {item['document_id'] for item in studies if item['study_type'] == 'animal' and item.get('species') == 'mouse'}
        else:
            kind = 'human' if target in ('人体', '人类') else 'animal'
            ids = {item['document_id'] for item in studies if item['study_type'] == kind}
        if not ids:
            raise BoundaryError('clarification_required')
        (negatives if negative else positives).append(ids)
    positive = set().union(*positives) if positives else set()
    negative = set().union(*negatives) if negatives else set()
    if positive & negative:
        raise BoundaryError('clarification_required')
    if len(positive) > 1 and not negatives and re.search(r'比较|对比', expression):
        return None
    chosen = positive if positives else all_ids - negative
    if len(chosen) != 1:
        raise BoundaryError('clarification_required')
    return [next(iter(chosen))]


def _context(db, user_id, conversation_id, *, lock=False):
    user = lock_boundary_row(db, User, user_id) if lock else db.get(User, user_id)
    conversation = lock_boundary_row(db, Conversation, conversation_id) if lock else db.get(Conversation, conversation_id)
    workspace = (lock_boundary_row(db, ResearchWorkspace, conversation.workspace_id) if lock else db.get(ResearchWorkspace, conversation.workspace_id)) if conversation and conversation.mode != MEMBER_CHAT_MODE and conversation.workspace_id else None
    if (user is None or not user.is_active or user.is_guest or conversation is None
        or conversation.user_id != user_id or conversation.deleted_at is not None
        or workspace is None or workspace.status != 'active'
        or not can_access_workspace(user, workspace)):
        raise HTTPException(status_code=404, detail='会话不可用。')
    return user, conversation, workspace


def _visible_query(db, user, workspace):
    query = db.query(Document).populate_existing().filter(Document.collection == workspace.collection,
        Document.evidence_mutating.is_(False), Document.status.in_(('indexed', 'ready')),
        or_(Document.owner_user_id == user.id,
            and_(Document.visibility == 'team', Document.team_value == user.team_value)))
    return query.filter(teaching_document_clause()) if is_teaching_workspace(workspace) else query


def read_scope(db, user_id, conversation_id, *, allow_invalid=False):
    user, conversation, workspace = _context(db, user_id, conversation_id, lock=True)
    documents = _visible_query(db, user, workspace).order_by(Document.id).with_for_update().all()
    saved = conversation.source_scope
    entries = saved.get('documents', []) if isinstance(saved, dict) else []
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise HTTPException(status_code=409, detail='已选资料已变化或不可访问，请重新选择。')
    studies = saved.get('studies') if isinstance(saved, dict) else None
    active = saved.get('active_document_ids') if isinstance(saved, dict) else None
    ids = [item.get('id') for item in entries]
    if studies is not None:
        if (not isinstance(studies, list) or not studies
            or any(not _valid_study(item) for item in studies)
            or len({item['document_id'] for item in studies}) != len(studies)
            or {item['document_id'] for item in studies} != set(ids)):
            raise HTTPException(status_code=409, detail='研究绑定无效，请重新确认。')
        if active is not None and (not isinstance(active, list) or not active or len(set(active)) != len(active)
                                   or not set(active).issubset(set(ids))):
            raise HTTPException(status_code=409, detail='研究范围无效，请重新确认。')
    elif active is not None:
        raise HTTPException(status_code=409, detail='研究绑定无效，请重新确认。')
    by_id = {doc.id: doc for doc in documents}
    invalid = any(item.get('id') not in by_id or by_id[item['id']].source_generation != item.get('generation')
                  or by_id[item['id']].authorization_revision != item.get('revision') for item in entries)
    if invalid and not allow_invalid:
        raise HTTPException(status_code=409, detail='已选资料已变化或不可访问，请重新选择。')
    available = []
    for doc in documents:
        chunk = db.query(DocumentChunk).filter_by(document_id=doc.id).order_by(DocumentChunk.chunk_index).first()
        available.append({'id': doc.id, 'label': doc.filename or f'资料 #{doc.id}',
                          'preview': (chunk.content[:160] if chunk else '')})
    return {'selected_document_ids': [] if invalid else ids, 'available': available, 'invalid': invalid,
            'studies': [] if invalid or studies is None else studies,
            'active_document_ids': [] if invalid or active is None else active,
            'revision': conversation.source_scope_revision}


def stage_scope(db, user, conversation, workspace, document_ids, *, studies=None):
    """Stage a source scope under the caller's user, conversation and workspace locks."""
    if len(document_ids) > 10 or len(set(document_ids)) != len(document_ids) or any(type(i) is not int or i <= 0 for i in document_ids):
        raise HTTPException(status_code=422, detail='所选资料无效。')
    if studies is not None and (not studies or len(studies) != len(document_ids)
        or any(not _valid_study(item) for item in studies)
        or len({item['document_id'] for item in studies}) != len(studies)
        or {item['document_id'] for item in studies} != set(document_ids)):
        raise HTTPException(status_code=422, detail='研究顺序或类型无效。')
    documents = []
    for identifier in sorted(document_ids):
        doc = lock_boundary_row(db, Document, identifier)
        if (doc is None or doc.collection != workspace.collection or doc.evidence_mutating
            or doc.status not in ('indexed', 'ready') or not doc.source_generation
            or not permitted_teaching_document(db, user, doc)
            or not (doc.owner_user_id == user.id or (doc.visibility == 'team' and doc.team_value == user.team_value))):
            raise HTTPException(status_code=404, detail='所选资料不可用。')
        documents.append({'id': doc.id, 'generation': doc.source_generation, 'revision': doc.authorization_revision})
    conversation.source_scope = {'documents': documents} if documents else None
    if studies is not None:
        conversation.source_scope = {'documents': documents, 'studies': studies}
    conversation.source_scope_revision += 1


def write_scope(db, user_id, conversation_id, document_ids, *, studies=None):
    try:
        user, conversation, workspace = _context(db, user_id, conversation_id, lock=True)
        stage_scope(db, user, conversation, workspace, document_ids, studies=studies)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return read_scope(db, user_id, conversation_id)


def apply_confirmed_study_scope(db, *, user_id, conversation_id, operation_id, attempt_id, message_id, question):
    """Apply an unambiguous reference to a user-confirmed study list."""
    try:
        info = read_scope(db, user_id, conversation_id)
        studies = info['studies']
        choices = resolve_study_intent(question, studies, info['selected_document_ids'], info['active_document_ids'])
        if choices is None:
            db.rollback()
            return
        conversation = lock_boundary_row(db, Conversation, conversation_id)
        operation = lock_boundary_row(db, ChatOperation, operation_id)
        message = lock_boundary_row(db, Message, message_id)
        if (conversation is None or operation is None or message is None
            or operation.conversation_id != conversation_id or operation.user_id != user_id
            or operation.user_message_id != message_id or operation.attempt_id != attempt_id
            or operation.state != 'running' or message.conversation_id != conversation_id
            or message.role != 'user' or not isinstance(message.meta, dict)
            or message.meta.get('source_scope_revision') != conversation.source_scope_revision):
            raise BoundaryError('access_changed')
        scope = dict(conversation.source_scope)
        if scope.get('active_document_ids') != choices:
            scope['active_document_ids'] = choices
            conversation.source_scope = scope
            conversation.source_scope_revision += 1
            message.meta = {**message.meta, 'source_scope_revision': conversation.source_scope_revision}
        db.commit()
    except HTTPException as exc:
        db.rollback()
        raise BoundaryError('access_changed' if exc.status_code == 404 else 'evidence_changed') from None
    except Exception:
        db.rollback()
        raise
