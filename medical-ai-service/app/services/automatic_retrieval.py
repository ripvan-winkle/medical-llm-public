"""Choose an authorized evidence scope before publishing a first automatic answer."""

from sqlalchemy import String, and_, cast, exists, func, literal, or_
from sqlalchemy.orm import Session

from app.common.workspace_keys import ACADEMIC_TEACHING_COLLECTION
from app.services.workspace_access import can_access_workspace, teaching_document_clause
from app.db.models import ChatOperation, Conversation, Document, DocumentChunk, Message, ResearchWorkspace, User
from app.services.request_boundary_foundation import BoundaryError, lock_boundary_row


def _answerable_documents(db: Session, user: User, workspaces):
    collections = [w.collection for w in workspaces if w.collection]
    shared = [w.collection for w in workspaces if w.owner_user_id is None and can_access_workspace(user, w)]
    query = db.query(Document).filter(
        Document.collection.in_(collections), Document.status.in_(('indexed', 'ready')),
        Document.evidence_mutating.is_(False), Document.source_generation.is_not(None),
        or_(Document.owner_user_id == user.id, and_(Document.collection.in_(shared),
            Document.visibility == 'team', Document.team_value == user.team_value)),
        exists().where(DocumentChunk.document_id == Document.id),
    )
    if ACADEMIC_TEACHING_COLLECTION in shared:
        return query.filter(or_(Document.collection != ACADEMIC_TEACHING_COLLECTION, teaching_document_clause()))
    return query.filter(Document.collection != ACADEMIC_TEACHING_COLLECTION)


def document_counts(db: Session, user: User, workspaces):
    rows = (_answerable_documents(db, user, workspaces)
            .with_entities(Document.collection, func.count(Document.id))
            .group_by(Document.collection).all())
    return {collection: count for collection, count in rows}


def find_chat_documents(db: Session, user: User, name: str, before: int | None, limit: int):
    from app.services.workspace_service import list_visible_workspaces

    visible = list_visible_workspaces(db, user.id)
    # Workspace requests resolve a member-owned key ahead of a sample with the same key.
    choices = {w.key: w for w in visible if w.owner_user_id is None and can_access_workspace(user, w)}
    choices.update({w.key: w for w in visible if w.owner_user_id == user.id})
    by_collection = {w.collection: w for w in choices.values()}
    label = func.coalesce(func.nullif(Document.filename, ''),
                          func.nullif(Document.meta['title'].as_string(), ''),
                          literal('资料 #') + cast(Document.id, String))
    query = _answerable_documents(db, user, choices.values()).with_entities(
        Document.id, Document.collection, label.label('name'), Document.owner_user_id)
    if term := name.strip():
        query = query.filter(label.icontains(term, autoescape=True))
    if before is not None:
        query = query.filter(Document.id < before)
    rows = query.order_by(Document.id.desc()).limit(limit + 1).all()
    return {
        'items': [{'id': row.id, 'name': row.name, 'workspace_key': by_collection[row.collection].key,
                   'workspace_name': by_collection[row.collection].display_name,
                   'source': 'mine' if row.owner_user_id == user.id else 'team'} for row in rows[:limit]],
        'next_cursor': rows[limit - 1].id if len(rows) > limit else None,
    }


def other_scopes(context):
    from app.services.workspace_service import list_visible_workspaces
    with context.factory() as db:
        user = db.get(User, context.user_id)
        if not user or not user.is_active or user.is_guest:
            raise BoundaryError('access_changed')
        scopes = [w for w in list_visible_workspaces(db, user.id) if w.id != context.workspace_id]
        counts = document_counts(db, user, scopes)
        return [(w.id, w.collection, w.authorization_revision) for w in scopes if counts.get(w.collection)]


def bind_first_hit(context, previous, target):
    with context.factory.begin() as db:
        user = lock_boundary_row(db, User, context.user_id)
        conv = lock_boundary_row(db, Conversation, context.conversation_id)
        current = lock_boundary_row(db, ResearchWorkspace, context.workspace_id)
        workspace = lock_boundary_row(db, ResearchWorkspace, target[0])
        operation = lock_boundary_row(db, ChatOperation, context.operation_id)
        if (not user or not user.is_active or user.is_guest or not conv or conv.deleted_at or conv.user_id != user.id
            or not current or current.status != 'active' or conv.workspace_id != current.id
            or previous != (user.authorization_revision, conv.authorization_revision, current.authorization_revision,
                            current.id, current.collection)
            or not workspace or workspace.status != 'active'
            or (workspace.id, workspace.collection, workspace.authorization_revision) != target
            or not can_access_workspace(user, workspace)
            or not operation or operation.state != 'running' or operation.attempt_id != context.operation_attempt
            or operation.user_id != user.id or operation.conversation_id != conv.id
            or operation.initial_conversation_id or operation.workspace_key or operation.requested_collection
            or conv.source_scope or conv.source_scope_revision or operation.user_message_id != context.message_id
            or db.query(Message.id).filter(Message.conversation_id == conv.id, Message.id != context.message_id).first()):
            raise BoundaryError('access_changed')
        conv.workspace_id = workspace.id
        conv.authorization_revision += 1
    context.workspace_id, context.collection = target[:2]
