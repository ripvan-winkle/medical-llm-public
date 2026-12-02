from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session
from ..deps import get_current_user, get_db
from ...core.security import create_access_token
from ...core.config import settings
from app.schemas.auth import Token, UserCreate, UserLogin, UserRead
from app.services.auth_service import authenticate_user, get_user_by_id
from app.services.refresh_session_service import (
    RefreshSessionUnavailable,
    refresh_sessions,
)
from app.db.models import User
from app.services.guest_access_service import check_guest_expiry, create_guest, guest_token, enforce_guest_creation_limit

router = APIRouter()


REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, token: str, max_age: int | None = None) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        max_age=max_age if max_age is not None else settings.AUTH_REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
        secure=settings.AUTH_COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        secure=settings.AUTH_COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )


def _require_trusted_origin(request: Request) -> None:
    if request.headers.get("origin") not in settings.auth_allowed_origin_list:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Untrusted request origin")


def _session_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication session storage is unavailable",
    )


@router.post("/login", response_model=Token)
def login(request: UserLogin, response: Response, db: Session = Depends(get_db)):
    user = authenticate_user(db, request.username, request.password)
    if user:
        try:
            refresh_token = refresh_sessions.issue(user.id)
        except RefreshSessionUnavailable as exc:
            raise _session_unavailable() from exc
        _set_refresh_cookie(response, refresh_token)
        access_token = create_access_token(subject=user.id)
        return {"access_token": access_token, "token_type": "bearer", "user": user}
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect username or password"
    )

@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(_request: UserCreate):
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Registration is temporarily disabled")


@router.get("/auth/me", response_model=UserRead)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/auth/refresh", response_model=Token)
def refresh_access_token(request: Request, response: Response, db: Session = Depends(get_db)):
    _require_trusted_origin(request)
    refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh session is missing")
    try:
        rotated = refresh_sessions.rotate(refresh_token)
    except RefreshSessionUnavailable as exc:
        raise _session_unavailable() from exc
    if rotated is None:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh session is invalid")
    user_id, new_refresh_token = rotated
    user = get_user_by_id(db, user_id)
    if user is None or not user.is_active:
        refresh_sessions.revoke(new_refresh_token)
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is inactive")
    try:
        check_guest_expiry(user)
    except HTTPException:
        refresh_sessions.revoke(new_refresh_token)
        _clear_refresh_cookie(response)
        raise
    _set_refresh_cookie(response, new_refresh_token, _guest_cookie_age(user))
    return {
        "access_token": guest_token(user) if user.is_guest else create_access_token(subject=user.id),
        "token_type": "bearer",
        "user": user,
    }


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response) -> Response:
    _require_trusted_origin(request)
    refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if refresh_token:
        try:
            refresh_sessions.revoke(refresh_token)
        except RefreshSessionUnavailable as exc:
            raise _session_unavailable() from exc
    _clear_refresh_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


def _guest_cookie_age(user: User) -> int | None:
    if not user.is_guest:
        return None
    from app.common.time import utc_now_naive
    return max(0, int((user.guest_expires_at - utc_now_naive()).total_seconds()))


@router.post("/auth/guest", response_model=Token)
def start_guest(request: Request, response: Response, db: Session = Depends(get_db)):
    _require_trusted_origin(request)
    existing = request.cookies.get(REFRESH_COOKIE_NAME)
    if existing:
        try:
            rotated = refresh_sessions.rotate(existing)
        except RefreshSessionUnavailable as exc:
            raise _session_unavailable() from exc
        if rotated:
            user = get_user_by_id(db, rotated[0])
            if user is not None and user.is_active and user.is_guest:
                try:
                    check_guest_expiry(user)
                except HTTPException:
                    refresh_sessions.revoke(rotated[1])
                    raise
                _set_refresh_cookie(response, rotated[1], _guest_cookie_age(user))
                return {"access_token": guest_token(user), "token_type": "bearer", "user": user}
            refresh_sessions.revoke(rotated[1])
    enforce_guest_creation_limit(request.client.host if request.client else "unknown")
    user = create_guest(db)
    try:
        refresh_token = refresh_sessions.issue(user.id)
    except RefreshSessionUnavailable as exc:
        raise _session_unavailable() from exc
    _set_refresh_cookie(response, refresh_token, _guest_cookie_age(user))
    return {"access_token": guest_token(user), "token_type": "bearer", "user": user}
