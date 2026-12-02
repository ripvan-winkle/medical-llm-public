from dataclasses import dataclass
import re
import unicodedata
from uuid import uuid4

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.common.chat_modes import MEMBER_CHAT_MODE
from app.common.workspace_keys import ACADEMIC_TEACHING_WORKSPACE_KEY, VISION_PILOT_WORKSPACE_KEY
from app.db.models import Conversation, Document, Message, ResearchWorkspace, User
from app.services.guest_access_service import sample_workspace, guest_error
from app.services.request_boundary_foundation import lock_boundary_row
from app.services.workspace_access import can_access_workspace, shared_workspace_clause


@dataclass(frozen=True)
class WorkspaceResolution:
    workspace: ResearchWorkspace
    source: str


def _workspace_key(display_name: str) -> str:
    normalized = unicodedata.normalize("NFKD", display_name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", normalized.lower())).strip("-") or "workspace"


def create_owned_workspace(db: Session, user: User, display_name: str, *, public_api: bool = False) -> ResearchWorkspace:
    name = " ".join(display_name.split())
    if not name:
        raise ValueError("Workspace display name is required")
    owner = lock_boundary_row(db, User, user.id)
    if owner is None or not owner.is_active or owner.is_guest:
        raise ValueError("Workspace owner is not available")
    key = _workspace_key(name)
    if public_api and key in {VISION_PILOT_WORKSPACE_KEY, ACADEMIC_TEACHING_WORKSPACE_KEY}:
        raise ValueError("This workspace name is reserved")
    existing = (
        db.query(ResearchWorkspace)
        .filter(ResearchWorkspace.owner_user_id == user.id, ResearchWorkspace.key == key)
        .with_for_update().populate_existing().one_or_none()
    )
    if existing is not None:
        if existing.deleted_at is None or db.query(ResearchWorkspace.id).filter(
            ResearchWorkspace.owner_user_id == user.id, ResearchWorkspace.display_name == name,
            ResearchWorkspace.deleted_at.is_(None),
        ).with_for_update().first() is not None:
            raise ValueError("A workspace with this name already exists")
        # Re-creating a name must never make an old workspace key resolve to a new identity.
        key = f"{key}-{uuid4().hex[:8]}"
    workspace = ResearchWorkspace(key=key, display_name=name, owner_user_id=user.id, is_sample=False)
    db.add(workspace)
    db.flush()
    workspace.collection = f"workspace-{workspace.id}"
    db.commit()
    db.refresh(workspace)
    return workspace


def _get_visible_workspace(db: Session, user_id: int, workspace_key: str) -> ResearchWorkspace:
    user = db.get(User, user_id)
    workspace = (
        db.query(ResearchWorkspace)
        .filter(ResearchWorkspace.key == workspace_key, ResearchWorkspace.owner_user_id == user_id, ResearchWorkspace.status == "active")
        .one_or_none()
    )
    if workspace is None:
        workspace = (
            db.query(ResearchWorkspace)
            .filter(ResearchWorkspace.key == workspace_key, shared_workspace_clause(user), ResearchWorkspace.status == "active")
            .one_or_none()
        )
    if workspace is None:
        if db.query(ResearchWorkspace.id).filter(ResearchWorkspace.key == workspace_key).first() is not None:
            raise PermissionError("Workspace is not available to this user")
        raise ValueError("Workspace not found")
    if not can_access_workspace(user, workspace):
        raise PermissionError("Workspace is not available to this user")
    return workspace


def get_owned_workspace_for_upload(db: Session, user: User, workspace_key: str) -> ResearchWorkspace:
    if not workspace_key:
        raise ValueError("Select a workspace before uploading")
    # Both upload paths commit a processing row before writing vectors.
    owner = lock_boundary_row(db, User, user.id)
    if owner is None or not owner.is_active or owner.is_guest:
        raise LookupError("Upload workspace is not available")
    workspace = (
        db.query(ResearchWorkspace)
        .filter(
            ResearchWorkspace.key == workspace_key,
            ResearchWorkspace.owner_user_id == user.id,
            ResearchWorkspace.is_sample.is_(False),
            ResearchWorkspace.status == "active",
        )
        .with_for_update().populate_existing().one_or_none()
    )
    if workspace is None or not workspace.collection:
        raise LookupError("Upload workspace is not available")
    return workspace


def member_workspace_collection(db: Session, user: User, workspace_key: str) -> str:
    if user.is_guest or not user.is_active:
        raise PermissionError("Workspace is not available to this user")
    workspace = _get_visible_workspace(db, user.id, workspace_key)
    if not workspace.collection:
        raise ValueError("Workspace has no searchable collection")
    return workspace.collection


def list_visible_workspaces(db: Session, user_id: int) -> list[ResearchWorkspace]:
    user = db.get(User, user_id)
    if user is not None and user.is_guest:
        return [sample_workspace(db)]
    return (
        db.query(ResearchWorkspace)
        .filter(
            ResearchWorkspace.status == "active",
            ResearchWorkspace.collection.is_not(None),
            ResearchWorkspace.deleted_at.is_(None),
            shared_workspace_clause(user) | (ResearchWorkspace.owner_user_id == user_id),
        )
        .order_by(ResearchWorkspace.is_sample.desc(), ResearchWorkspace.display_name.asc())
        .all()
    )


def bind_workspace_to_conversation(
    db: Session, user: User, conversation: Conversation, workspace_key: str, *, commit: bool = True,
) -> WorkspaceResolution:
    if conversation.user_id != user.id:
        raise PermissionError("Conversation is not available to this user")
    if getattr(user, "is_guest", False) and workspace_key != sample_workspace(db).key:
        raise guest_error("GUEST_FORBIDDEN", "游客仅可使用示例知识库。")
    workspace = _get_visible_workspace(db, user.id, workspace_key)
    if not workspace.collection:
        raise ValueError("Workspace has no searchable collection")
    if conversation.workspace_id and conversation.workspace_id != workspace.id:
        raise ValueError("Start or select a conversation for the requested workspace")
    _bind_workspace(db, conversation, workspace, commit=commit)
    return WorkspaceResolution(workspace=workspace, source="explicit_user_choice")


def _sample_workspace(db: Session) -> ResearchWorkspace:
    workspace = (
        db.query(ResearchWorkspace)
        .filter(ResearchWorkspace.key == "aidd-sample", ResearchWorkspace.is_sample.is_(True))
        .one_or_none()
    )
    if workspace is None or not workspace.collection:
        raise ValueError("No usable sample workspace is configured")
    return workspace


def _owned_workspace_filters(user_id: int):
    return (
        ResearchWorkspace.owner_user_id == user_id,
        ResearchWorkspace.is_sample.is_(False),
        ResearchWorkspace.status == "active",
        ResearchWorkspace.collection.is_not(None),
    )


def _last_used_workspace(db: Session, user_id: int) -> ResearchWorkspace | None:
    return (
        db.query(ResearchWorkspace)
        .join(Conversation, Conversation.workspace_id == ResearchWorkspace.id)
        .join(Message, Message.conversation_id == Conversation.id)
        .filter(*_owned_workspace_filters(user_id), Conversation.user_id == user_id, Message.role == "assistant")
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .first()
    )


def _workspace_with_most_documents(db: Session, user_id: int) -> ResearchWorkspace | None:
    return (
        db.query(ResearchWorkspace)
        .outerjoin(
            Document,
            and_(
                Document.collection == ResearchWorkspace.collection,
                Document.owner_user_id == user_id,
            ),
        )
        .filter(*_owned_workspace_filters(user_id))
        .group_by(ResearchWorkspace.id)
        .order_by(func.count(Document.id).desc(), ResearchWorkspace.id.asc())
        .first()
    )


def _bind_workspace(db: Session, conversation: Conversation, workspace: ResearchWorkspace, *, commit: bool = True) -> None:
    user = db.query(User).filter_by(id=conversation.user_id).with_for_update().populate_existing().one_or_none()
    locked = db.query(Conversation).filter_by(id=conversation.id).with_for_update().populate_existing().one_or_none()
    target = db.query(ResearchWorkspace).filter_by(id=workspace.id).with_for_update().populate_existing().one_or_none()
    if (user is None or not user.is_active or locked is None or locked.user_id != user.id
        or locked.deleted_at is not None or locked.mode == MEMBER_CHAT_MODE or target is None or target.status != "active"
        or not can_access_workspace(user, target)):
        raise PermissionError("Workspace binding is no longer authorized")
    if locked.workspace_id != target.id:
        locked.workspace_id = target.id
        locked.authorization_revision += 1
    db.add(locked)
    if commit:
        db.commit()
        db.refresh(locked)
    else:
        db.flush()


def resolve_workspace_for_conversation(
    db: Session,
    user: User,
    conversation: Conversation,
    *,
    workspace_key: str | None = None,
    commit: bool = True,
) -> WorkspaceResolution:
    if conversation.user_id != user.id:
        raise PermissionError("Conversation is not available to this user")
    if conversation.mode == MEMBER_CHAT_MODE:
        raise PermissionError("Member conversations cannot be bound to workspaces")
    if getattr(user, "is_guest", False):
        guest_workspace = sample_workspace(db)
        if workspace_key and workspace_key != guest_workspace.key:
            raise guest_error("GUEST_FORBIDDEN", "游客仅可使用示例知识库。")
        _bind_workspace(db, conversation, guest_workspace, commit=commit)
        return WorkspaceResolution(workspace=guest_workspace, source="sample")
    if workspace_key:
        return bind_workspace_to_conversation(db, user, conversation, workspace_key, commit=commit)
    elif conversation.workspace_id:
        workspace = conversation.workspace
        if workspace is None:
            raise ValueError("Conversation workspace is missing")
        workspace = _get_visible_workspace(db, user.id, workspace.key)
        return WorkspaceResolution(workspace=workspace, source="explicit_user_choice")
    else:
        if db.query(Message.id).filter(Message.conversation_id == conversation.id).first() is not None:
            raise ValueError("Choose a workspace explicitly for this conversation")
        workspace = _last_used_workspace(db, user.id)
        if workspace is not None:
            source = "last_used"
        else:
            workspace = _workspace_with_most_documents(db, user.id)
            if workspace is not None:
                source = "most_documents"
            else:
                workspace = _sample_workspace(db)
                source = "sample"

    # An automatically chosen empty topic cannot contribute evidence to this turn.
    from app.services.automatic_retrieval import document_counts
    visible = list_visible_workspaces(db, user.id)
    counts = document_counts(db, user, visible)
    if counts and not counts.get(workspace.collection):
        workspace = max((item for item in visible if counts.get(item.collection)),
                        key=lambda item: (counts[item.collection], -item.id))
        source = "most_documents"

    if not workspace.collection:
        raise ValueError("Workspace has no searchable collection")
    _bind_workspace(db, conversation, workspace, commit=commit)
    return WorkspaceResolution(workspace=workspace, source=source)
