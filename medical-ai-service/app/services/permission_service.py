from __future__ import annotations

from collections.abc import Iterable
from typing import Any

ROLE_USER = "user"
ROLE_ADMIN = "admin"
ROLE_SUPER_ADMIN = "super_admin"

TEAM_MEDICAL_AFFAIRS = "medical_affairs"
TEAM_ACADEMIC_RESEARCH = "academic_research"

VISIBILITY_PRIVATE = "private"
VISIBILITY_TEAM = "team"

VALID_ROLES = {ROLE_USER, ROLE_ADMIN, ROLE_SUPER_ADMIN}
VALID_TEAM_VALUES = {TEAM_MEDICAL_AFFAIRS, TEAM_ACADEMIC_RESEARCH}
VALID_VISIBILITIES = {VISIBILITY_PRIVATE, VISIBILITY_TEAM}


def validate_role(value: str) -> str:
    if value not in VALID_ROLES:
        raise ValueError(f"Invalid role: {value}")
    return value


def validate_team_value(value: str) -> str:
    if value not in VALID_TEAM_VALUES:
        raise ValueError(f"Invalid team_value: {value}")
    return value


def validate_visibility(value: str) -> str:
    if value not in VALID_VISIBILITIES:
        raise ValueError(f"Invalid visibility: {value}")
    return value


def is_super_admin(user: Any) -> bool:
    return getattr(user, "role", ROLE_USER) == ROLE_SUPER_ADMIN


def is_admin(user: Any) -> bool:
    return getattr(user, "role", ROLE_USER) in {ROLE_ADMIN, ROLE_SUPER_ADMIN}


def _owner_id(document: Any) -> int | None:
    return getattr(document, "owner_user_id", None) or getattr(document, "user_id", None)


def can_view_document(user: Any, document: Any) -> bool:
    if is_super_admin(user):
        return True
    if _owner_id(document) == getattr(user, "id", None):
        return True
    return (
        getattr(document, "visibility", VISIBILITY_PRIVATE) == VISIBILITY_TEAM
        and getattr(document, "team_value", None) == getattr(user, "team_value", None)
    )


def can_manage_document(user: Any, document: Any) -> bool:
    if getattr(user, "is_guest", False):
        return False
    if is_super_admin(user):
        return True
    if _owner_id(document) == getattr(user, "id", None):
        return True
    return (
        getattr(user, "role", ROLE_USER) == ROLE_ADMIN
        and getattr(document, "visibility", VISIBILITY_PRIVATE) == VISIBILITY_TEAM
        and getattr(document, "team_value", None) == getattr(user, "team_value", None)
    )


def can_delete_document(user: Any, document: Any) -> bool:
    if getattr(user, "is_guest", False):
        return False
    if is_super_admin(user):
        return True
    return _owner_id(document) == getattr(user, "id", None)


def build_milvus_permission_filter(user_id: int, team_value: str, role: str = ROLE_USER) -> str:
    validate_team_value(team_value)
    if role != "guest":
        validate_role(role)
    return (
        f'(metadata["visibility"] == "{VISIBILITY_TEAM}" && metadata["team_value"] == "{team_value}")'
        f' || metadata["owner_user_id"] == {user_id}'
    )


def build_milvus_exclusion_filter(
    *,
    excluded_source_datasets: Iterable[str] | None = None,
) -> str | None:
    datasets = [item.strip() for item in (excluded_source_datasets or []) if item and item.strip()]
    if not datasets:
        return None
    clauses = [f'metadata["source_dataset"] != "{dataset}"' for dataset in datasets]
    return " && ".join(clauses)


def _metadata_owner(metadata: dict[str, Any]) -> int | None:
    owner = metadata.get("owner_user_id", metadata.get("user_id"))
    try:
        return int(owner) if owner is not None else None
    except (TypeError, ValueError):
        return None


def _metadata_allowed(metadata: dict[str, Any], user_id: int, team_value: str, role: str) -> bool:
    if role == ROLE_SUPER_ADMIN:
        # Normal chat/search for super admins still uses the same user/team scope.
        pass
    owner = _metadata_owner(metadata)
    visibility = metadata.get("visibility") or VISIBILITY_PRIVATE
    doc_team = metadata.get("team_value")
    if owner == user_id:
        return True
    return visibility == VISIBILITY_TEAM and doc_team == team_value


def filter_docs_by_permission(
    docs: Iterable[dict[str, Any]],
    user_id: int,
    team_value: str,
    role: str = ROLE_USER,
) -> list[dict[str, Any]]:
    validate_team_value(team_value)
    if role != "guest":
        validate_role(role)
    return [
        doc
        for doc in docs
        if _metadata_allowed(doc.get("metadata") or {}, user_id=user_id, team_value=team_value, role=role)
    ]


SAFE_CITATION_METADATA_KEYS = {"filename", "document_id", "chunk_index", "source_type", "retrieval_source", "score", "pmcid"}


def trim_citation_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    source = metadata or {}
    return {key: source[key] for key in SAFE_CITATION_METADATA_KEYS if key in source}
