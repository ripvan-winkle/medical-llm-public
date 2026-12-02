from datetime import datetime
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.api.deps import get_db, require_role
from app.core.config import settings
from app.db.models import User
from app.services.guest_access_service import guest_setting, set_guest_setting

router = APIRouter()


class GuestAccessRead(BaseModel):
    enabled: bool
    updated_at: datetime | None = None
    updated_by: int | None = None


class GuestAccessUpdate(BaseModel):
    enabled: bool


@router.get("/features")
def features(db: Session = Depends(get_db)):
    from app.single_worker_server import single_worker_guard
    from app.ai.llm.protected_factory import protected_provider_configured

    protected_ready = (
        (settings.MEMBER_CHAT_ENABLED or settings.PROTECTED_RAG_ENABLED)
        and single_worker_guard() and protected_provider_configured()
    )
    return {
        "guest_enabled": guest_setting(db)["enabled"],
        "member_chat_enabled": settings.MEMBER_CHAT_ENABLED and protected_ready,
        "protected_rag_enabled": settings.PROTECTED_RAG_ENABLED and protected_ready,
        "academic_team_auto_chat_enabled": (
            settings.ACADEMIC_TEAM_AUTO_CHAT_ENABLED and settings.MEMBER_CHAT_ENABLED and protected_ready
        ),
        "evidence_review_enabled": False,
    }


@router.get("/admin/guest-access", response_model=GuestAccessRead)
def read_guest_access(db: Session = Depends(get_db), user: User = Depends(require_role("admin", "super_admin"))):
    return guest_setting(db)


@router.patch("/admin/guest-access", response_model=GuestAccessRead)
def update_guest_access(body: GuestAccessUpdate, db: Session = Depends(get_db), user: User = Depends(require_role("admin", "super_admin"))):
    return set_guest_setting(db, user, body.enabled)
