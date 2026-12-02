"""Access rules for owned, public sample, and academic teaching workspaces."""

import hashlib
import json

from sqlalchemy import Column, Integer, MetaData, String, Table, and_, exists, or_

from app.common.workspace_keys import ACADEMIC_TEACHING_COLLECTION, ACADEMIC_TEACHING_WORKSPACE_KEY
from app.core.config import settings
from app.db.models import Document, ResearchWorkspace
from app.services.permission_service import TEAM_ACADEMIC_RESEARCH

TEACHING_EDITIONS = {"E1": "r1", "E2": "r1", "E3": "r1", "E4": "r1", "E5": "r3"}
teaching_releases = Table(
    "academic_teaching_releases", MetaData(),
    Column("label", String), Column("fingerprint", String), Column("document_id", Integer),
)


def academic_teaching_member(user) -> bool:
    return bool(user and user.is_active and not user.is_guest and user.team_value == TEAM_ACADEMIC_RESEARCH)


def is_teaching_workspace(workspace) -> bool:
    return (
        workspace.key == ACADEMIC_TEACHING_WORKSPACE_KEY
        and workspace.collection == ACADEMIC_TEACHING_COLLECTION
        and workspace.owner_user_id is None and not workspace.is_sample
    )


def teaching_workspace_clause():
    return and_(
        ResearchWorkspace.key == ACADEMIC_TEACHING_WORKSPACE_KEY,
        ResearchWorkspace.collection == ACADEMIC_TEACHING_COLLECTION,
        ResearchWorkspace.owner_user_id.is_(None),
        ResearchWorkspace.is_sample.is_(False),
    )


def shared_workspace_clause(user):
    sample = and_(ResearchWorkspace.owner_user_id.is_(None), ResearchWorkspace.is_sample.is_(True),
                  or_(ResearchWorkspace.collection.is_(None), ResearchWorkspace.collection != ACADEMIC_TEACHING_COLLECTION))
    if settings.ACADEMIC_TEACHING_SCOPE_ENABLED and academic_teaching_member(user):
        return or_(sample, teaching_workspace_clause())
    return sample


def can_access_workspace(user, workspace):
    if not user or not user.is_active or workspace.status != "active" or workspace.deleted_at is not None:
        return False
    if workspace.collection == ACADEMIC_TEACHING_COLLECTION:
        return (
            settings.ACADEMIC_TEACHING_SCOPE_ENABLED
            and is_teaching_workspace(workspace) and academic_teaching_member(user)
        )
    if workspace.owner_user_id == user.id and not user.is_guest:
        return True
    return workspace.is_sample and workspace.owner_user_id is None


def teaching_document_clause():
    return and_(
        Document.visibility == "team", Document.team_value == TEAM_ACADEMIC_RESEARCH,
        Document.source_generation.is_not(None), Document.status.in_(("indexed", "ready")),
        Document.evidence_mutating.is_(False),
        exists().where(teaching_releases.c.document_id == Document.id,
                       teaching_releases.c.label.in_(tuple(TEACHING_EDITIONS))),
    )


def permitted_teaching_document(db, user, document):
    if document.collection != ACADEMIC_TEACHING_COLLECTION:
        return True
    if not academic_teaching_member(user) or not settings.ACADEMIC_TEACHING_SCOPE_ENABLED:
        return False
    source = (document.meta or {}).get("academic_teaching")
    if not isinstance(source, dict) or not isinstance(source.get("label"), str) or source["label"] not in TEACHING_EDITIONS:
        return False
    label = source["label"]
    if source.get("local_edition") != TEACHING_EDITIONS[label]:
        return False
    fingerprint = hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if (document.visibility != "team" or document.team_value != TEAM_ACADEMIC_RESEARCH
        or document.evidence_mutating or document.status not in {"ready", "indexed"} or not document.source_generation):
        return False
    approved = db.execute(teaching_releases.select().where(
        teaching_releases.c.document_id == document.id, teaching_releases.c.label == label,
        teaching_releases.c.fingerprint == fingerprint,
    )).first()
    return approved is not None
