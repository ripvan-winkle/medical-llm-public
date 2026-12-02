from typing import Literal

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import Session

from app.common.time import utc_now_naive
from app.common.workspace_keys import VISION_PILOT_WORKSPACE_KEY
from app.core.config import settings
from app.db.models import Conversation, Document, ResearchWorkspace, User
from app.db.models.vision_knowledge import VisionKnowledgeTurn
from app.db.models.vision_pilot import VisionPilotTurn
from app.schemas.chat import WorkspaceManagementRead
from app.services.permission_service import ROLE_ADMIN, ROLE_SUPER_ADMIN, ROLE_USER
from app.services.request_boundary_foundation import lock_boundary_row

def _protected_vision_workspace():
    return or_(
        ResearchWorkspace.key == VISION_PILOT_WORKSPACE_KEY,
        ResearchWorkspace.id.in_(settings.WORKSPACE_MANAGEMENT_PROTECTED_IDS),
        exists().where(VisionPilotTurn.workspace_id == ResearchWorkspace.id),
        exists().where(VisionKnowledgeTurn.workspace_id == ResearchWorkspace.id),
    )


def ordinary_team_member():
    protected_owner = exists().where(ResearchWorkspace.owner_user_id == User.id, _protected_vision_workspace())
    return and_(User.role == ROLE_USER, User.is_guest.is_(False), ~protected_owner)


def _not_found() -> HTTPException:
    return HTTPException(404, detail="课题不存在或不可管理。")


def _member(db: Session, user_id: int) -> User:
    user = lock_boundary_row(db, User, user_id)
    if user is None or not user.is_active or user.is_guest:
        raise HTTPException(403, detail="仅有效成员可管理课题。")
    return user


def _manage_scope(db: Session, actor: User):
    query = db.query(ResearchWorkspace, User.username).join(User, User.id == ResearchWorkspace.owner_user_id).filter(
        ResearchWorkspace.deleted_at.is_(None),
        ResearchWorkspace.is_sample.is_(False),
        User.is_guest.is_(False),
        ~_protected_vision_workspace(),
    )
    if actor.role == ROLE_SUPER_ADMIN:
        return query
    return query.filter(or_(
        User.id == actor.id,
        and_(actor.role == ROLE_ADMIN, User.role == ROLE_USER, User.team_value == actor.team_value),
    ))


def _live_conversation(workspace_id):
    return and_(Conversation.workspace_id == workspace_id, Conversation.deleted_at.is_(None))


def _read(workspace: ResearchWorkspace, username: str, *, can_delete: bool) -> WorkspaceManagementRead:
    return WorkspaceManagementRead.model_validate({
        "id": workspace.id, "key": workspace.key, "display_name": workspace.display_name,
        "status": workspace.status, "owner_username": username, "can_delete": can_delete,
    })


def list_managed_workspaces(db: Session, user_id: int) -> list[WorkspaceManagementRead]:
    actor = _member(db, user_id)
    has_documents = exists().where(Document.collection == ResearchWorkspace.collection)
    has_conversations = exists().where(_live_conversation(ResearchWorkspace.id))
    rows = (_manage_scope(db, actor).add_columns(~or_(has_documents, has_conversations))
            .order_by(ResearchWorkspace.display_name, ResearchWorkspace.id).all())
    return [_read(workspace, username, can_delete=allowed) for workspace, username, allowed in rows]


def _lock_workspace(db: Session, user_id: int, workspace_id: int) -> tuple[ResearchWorkspace, str]:
    preview = db.query(ResearchWorkspace.owner_user_id).filter_by(id=workspace_id).one_or_none()
    if preview is None or preview.owner_user_id is None:
        raise _not_found()
    owner_id = preview.owner_user_id
    for identifier in sorted({user_id, owner_id}):
        if identifier == user_id:
            actor = _member(db, identifier)
        else:
            lock_boundary_row(db, User, identifier)
    row = (_manage_scope(db, actor).filter(ResearchWorkspace.id == workspace_id,
                                          ResearchWorkspace.owner_user_id == owner_id)
           .with_for_update().populate_existing().one_or_none())
    if row is None:
        raise _not_found()
    return row[0], row[1]


def _can_retire(db: Session, workspace: ResearchWorkspace) -> bool:
    # Use current locking reads after any wait for an in-progress upload or topic binding.
    if workspace.collection and db.query(Document.id).filter(Document.collection == workspace.collection).with_for_update().first():
        return False
    return db.query(Conversation.id).filter(_live_conversation(workspace.id)).with_for_update().first() is None


def set_workspace_status(db: Session, user_id: int, workspace_id: int,
                         status: Literal["active", "archived"]) -> WorkspaceManagementRead:
    workspace, username = _lock_workspace(db, user_id, workspace_id)
    if workspace.status != status:
        workspace.status = status
        workspace.authorization_revision += 1
    result = _read(workspace, username, can_delete=_can_retire(db, workspace))
    db.commit()
    return result


def retire_workspace(db: Session, user_id: int, workspace_id: int) -> None:
    workspace, _ = _lock_workspace(db, user_id, workspace_id)
    if not _can_retire(db, workspace):
        raise HTTPException(409, detail={"code": "WORKSPACE_NOT_EMPTY", "message": "课题仍有资料或会话，可先归档。"})
    workspace.status = "archived"
    workspace.deleted_at = utc_now_naive()
    workspace.authorization_revision += 1
    db.commit()
