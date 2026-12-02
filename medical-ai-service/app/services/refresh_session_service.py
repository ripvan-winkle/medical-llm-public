from __future__ import annotations

import hashlib
import json
import secrets
from typing import cast

import redis

from app.core.config import settings


class RefreshSessionUnavailable(RuntimeError):
    """Raised when a refresh session cannot be persisted safely."""


class RefreshSessionStore:
    def __init__(self, client: redis.Redis | None = None) -> None:
        self.client = client or redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )

    @staticmethod
    def _key(token: str) -> str:
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        return f"auth:refresh:{digest}"

    @property
    def ttl_seconds(self) -> int:
        return settings.AUTH_REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60

    def issue(self, user_id: int) -> str:
        token = secrets.token_urlsafe(48)
        try:
            stored = self.client.set(
                self._key(token),
                json.dumps({"user_id": user_id}),
                ex=self.ttl_seconds,
                nx=True,
            )
        except redis.RedisError as exc:
            raise RefreshSessionUnavailable("Refresh session storage is unavailable") from exc
        if not stored:
            raise RefreshSessionUnavailable("Could not create refresh session")
        return token

    def rotate(self, token: str) -> tuple[int, str] | None:
        try:
            payload = cast(str | None, self.client.getdel(self._key(token)))
        except redis.RedisError as exc:
            raise RefreshSessionUnavailable("Refresh session storage is unavailable") from exc
        if payload is None:
            return None
        try:
            user_id = int(json.loads(payload)["user_id"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return None
        return user_id, self.issue(user_id)

    def revoke(self, token: str) -> bool:
        try:
            return bool(self.client.delete(self._key(token)))
        except redis.RedisError as exc:
            raise RefreshSessionUnavailable("Refresh session storage is unavailable") from exc


refresh_sessions = RefreshSessionStore()
