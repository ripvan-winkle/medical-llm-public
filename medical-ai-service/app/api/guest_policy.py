from fastapi import Depends, Request
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.db.models import ChatOperation, User
from app.services.guest_access_service import acquire_generation, guest_error, guest_route_allowed, sample_workspace


async def enforce_guest_policy(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not getattr(user, "is_guest", False):
        return
    path = request.url.path.removeprefix(settings.API_V1_STR)
    if not guest_route_allowed(request.method, path):
        raise guest_error("GUEST_FORBIDDEN", "此操作需要正式账号，请登录。")
    if request.method in {"POST", "PATCH"} and ("-chat" in path or path.endswith("/workspace")):
        body = await request.json()
        sample = sample_workspace(db)
        if body.get("workspace_key") not in (None, sample.key) or body.get("collection") not in (None, sample.collection):
            raise guest_error("GUEST_FORBIDDEN", "游客仅可使用示例知识库。")
        if body.get("conversation_history"):
            raise guest_error("GUEST_FORBIDDEN", "游客追问请使用本人会话。")
    if request.method == "POST" and "-chat" in path:
        operation_id = body.get("operation_id")
        if isinstance(operation_id, str):
            existing = db.query(ChatOperation).filter_by(user_id=user.id, operation_id=operation_id).first()
            if existing is not None and existing.state in {"complete", "running"}:
                return
        request.state.guest_generation_token = acquire_generation(db, user)
