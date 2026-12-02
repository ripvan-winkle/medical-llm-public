from datetime import timedelta
import re
import secrets

from fastapi import HTTPException
from sqlalchemy import update, delete
from sqlalchemy.orm import Session

from app.common.time import utc_now_naive
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import ResearchWorkspace, User
from app.db.models.feature_setting import FeatureSetting, FeatureSettingAudit, GuestGenerationLease


def guest_error(code: str, message: str, status_code: int = 403) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message})


def check_guest_expiry(user: User) -> None:
    if getattr(user, "is_guest", False):
        expiry = user.guest_expires_at
        if expiry is None or expiry.replace(tzinfo=None) <= utc_now_naive():
            raise guest_error("GUEST_EXPIRED", "游客体验已到期，请登录。", 401)


def guest_token(user: User) -> str:
    check_guest_expiry(user)
    remaining = user.guest_expires_at.replace(tzinfo=None) - utc_now_naive()
    duration = min(remaining, timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    return create_access_token(user.id, expires_delta=duration)


def sample_workspace(db: Session) -> ResearchWorkspace:
    workspace = db.query(ResearchWorkspace).filter(
        ResearchWorkspace.key == settings.GUEST_SAMPLE_WORKSPACE_KEY,
        ResearchWorkspace.is_sample.is_(True), ResearchWorkspace.owner_user_id.is_(None),
        ResearchWorkspace.status == "active", ResearchWorkspace.collection.is_not(None),
    ).one_or_none()
    if workspace is None or not workspace.collection:
        raise guest_error("GUEST_CLOSED", "示例知识库暂不可用。", 503)
    return workspace


def guest_setting(db: Session) -> dict:
    row = db.get(FeatureSetting, "guest_access")
    return {"enabled": bool(row and row.enabled), "updated_at": row.updated_at if row else None,
            "updated_by": row.updated_by if row else None}


def set_guest_setting(db: Session, actor: User, enabled: bool) -> dict:
    if enabled:
        sample_workspace(db)
    row = db.get(FeatureSetting, "guest_access")
    if row is None:
        row = FeatureSetting(key="guest_access")
    row.enabled, row.updated_by, row.updated_at = enabled, actor.id, utc_now_naive()
    db.add(row)
    db.add(FeatureSettingAudit(key="guest_access", enabled=enabled, actor_id=actor.id, result="success"))
    db.commit()
    return guest_setting(db)


def create_guest(db: Session) -> User:
    if not guest_setting(db)["enabled"]:
        raise guest_error("GUEST_CLOSED", "游客体验暂未开放。")
    sample_workspace(db)
    user = User(username=f"guest_{secrets.token_hex(16)}", hashed_password="!guest-no-password",
                role="user", team_value="academic_research", is_active=True, is_guest=True,
                guest_expires_at=utc_now_naive() + timedelta(hours=settings.GUEST_SESSION_HOURS))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


GUEST_ROUTES = {
    "GET": (r"/auth/me", r"/workspaces", r"/documents", r"/documents/\d+", r"/conversations", r"/conversations/\d+/messages", r"/conversations/\d+/messages/\d+/review-snapshot", r"/conversations/\d+/messages/\d+/reviews/[A-Za-z0-9_-]+(?:/sources/[A-Za-z0-9_-]+)?", r"/chat-operations/[A-Za-z0-9_-]+"),
    "POST": (r"/(?:rag|agent)-chat(?:/stream)?", r"/chat-operations/[A-Za-z0-9_-]+/stop", r"/conversations/\d+/messages/\d+/reviews(?:/[A-Za-z0-9_-]+/stop)?", r"/conversations/bulk-delete", r"/conversations/\d+/citations/verify"),
    "PATCH": (r"/conversations/\d+/(?:rename|archive|workspace)",),
    "DELETE": (r"/conversations/\d+",),
}


def guest_route_allowed(method: str, path: str) -> bool:
    return any(re.fullmatch(pattern, path) for pattern in GUEST_ROUTES.get(method, ()))


def acquire_generation(db: Session, user: User) -> str:
    # Lock the identity before counting leases so separate workers cannot both claim a slot.
    locked = db.query(User).filter(User.id == user.id).with_for_update().populate_existing().one()
    check_guest_expiry(locked)
    now = utc_now_naive()
    db.execute(delete(GuestGenerationLease).where(GuestGenerationLease.user_id == user.id, GuestGenerationLease.expires_at <= now))
    # A locking read is required under MySQL REPEATABLE READ; COUNT could reuse a stale snapshot.
    active = len(db.query(GuestGenerationLease.token).filter(GuestGenerationLease.user_id == user.id).with_for_update().all())
    if locked.guest_generations >= settings.GUEST_GENERATION_LIMIT:
        db.rollback()
        raise guest_error("GUEST_LIMIT", "游客体验次数已用完，请登录。", 429)
    if active >= settings.GUEST_CONCURRENCY_LIMIT:
        db.rollback()
        raise guest_error("GUEST_CONCURRENCY", "请等待当前回答完成。", 429)
    token = secrets.token_hex(24)
    locked.guest_generations += 1
    db.add(GuestGenerationLease(token=token, user_id=user.id, expires_at=now + timedelta(seconds=settings.GUEST_LEASE_SECONDS)))
    db.commit()
    return token


def renew_generation(db: Session, token: str) -> bool:
    result = db.execute(update(GuestGenerationLease).where(GuestGenerationLease.token == token)
        .values(expires_at=utc_now_naive() + timedelta(seconds=settings.GUEST_LEASE_SECONDS)))
    db.commit()
    return result.rowcount == 1


def release_generation(db: Session, token: str) -> None:
    db.execute(delete(GuestGenerationLease).where(GuestGenerationLease.token == token))
    db.commit()


def chat_history(db: Session, user: User, conversation_id: int, supplied):
    from app.services.chat_service import get_user_conversation, list_messages
    from app.services.citation_access_service import safe_message
    conversation = get_user_conversation(db, user.id, conversation_id)
    return [{"role": row.role, "content": safe_message(db, user, conversation, row)[0]}
            for row in list_messages(db, user.id, conversation_id) if row.role == "user"]


def enforce_guest_creation_limit(client_ip: str) -> None:
    import hashlib
    import hmac
    import redis
    identity = hmac.new(settings.SECRET_KEY.encode(), client_ip.encode(), hashlib.sha256).hexdigest()
    client = redis.Redis(host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=settings.REDIS_DB,
                         socket_connect_timeout=1, socket_timeout=1)
    script = "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],3600) end; return n"
    try:
        count = int(client.eval(script, 1, f"guest:create:{identity}"))
    except redis.RedisError as exc:
        raise guest_error("GUEST_CLOSED", "游客会话服务暂不可用。", 503) from exc
    finally:
        client.close()
    if count > settings.GUEST_CREATION_PER_HOUR:
        raise guest_error("GUEST_LIMIT", "体验会话创建过于频繁，请稍后重试。", 429)
