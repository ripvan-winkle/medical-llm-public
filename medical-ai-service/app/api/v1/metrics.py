from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import require_role
from app.db.models import User
from app.services.permission_service import ROLE_ADMIN, ROLE_SUPER_ADMIN

router = APIRouter()


@router.get("/metrics")
def get_metrics(
    request: Request,
    window_minutes: int = Query(default=15, ge=1, le=1440),
    _: User = Depends(require_role(ROLE_ADMIN, ROLE_SUPER_ADMIN)),
):
    return request.app.state.metrics_store.snapshot(window_minutes=window_minutes)
