from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence, cast

from app.core.config import settings
from app.db.models.user import User
from app.db.session import SessionLocal
from app.services.permission_service import can_view_document, validate_team_value


class EvaluationIdentityError(RuntimeError):
    pass


@dataclass(frozen=True)
class EvaluationIdentity:
    user_id: int
    team_value: str
    role: str


@dataclass(frozen=True)
class VisibilityReport:
    complete: bool
    documents: list[dict[str, Any]]


def verify_identity_visibility(identity: EvaluationIdentity, documents: Sequence[Any]) -> VisibilityReport:
    try:
        validate_team_value(identity.team_value)
    except ValueError:
        return VisibilityReport(complete=False, documents=[])
    user = type("EvaluationUser", (), {"id": identity.user_id, "team_value": identity.team_value, "role": "user"})()
    rows = []
    for document in documents:
        visible = can_view_document(user, document)
        rows.append(
            {
                "document_id": getattr(document, "id", None),
                "pmcid": (getattr(document, "meta", None) or {}).get("pmcid"),
                "owner_user_id": getattr(document, "owner_user_id", None),
                "visibility": getattr(document, "visibility", None),
                "team_value": getattr(document, "team_value", None),
                "visible": visible,
                "reason": "visible" if visible else "permission_denied",
            }
        )
    return VisibilityReport(complete=bool(rows) and all(row["visible"] for row in rows), documents=rows)


def load_evaluation_identity() -> EvaluationIdentity:
    if settings.EVALUATION_USER_ID is None:
        raise EvaluationIdentityError("EVALUATION_USER_ID must name an active persisted user")
    with SessionLocal() as session:
        user = session.get(User, settings.EVALUATION_USER_ID)
        if user is None or not user.is_active:
            raise EvaluationIdentityError("EVALUATION_USER_ID must name an active persisted user")
        try:
            team_value = validate_team_value(cast(str, user.team_value))
        except ValueError as exc:
            raise EvaluationIdentityError("EVALUATION_USER_ID has an invalid team_value") from exc
        return EvaluationIdentity(
            user_id=cast(int, user.id),
            team_value=team_value,
            role=cast(str, user.role),
        )
