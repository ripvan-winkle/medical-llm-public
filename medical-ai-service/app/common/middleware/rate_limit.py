from __future__ import annotations

import logging

import redis
from fastapi import Request
from fastapi.responses import JSONResponse
import jwt
from jwt import InvalidTokenError as JWTError
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import settings

logger = logging.getLogger(__name__)

EXCLUDED_PATHS = (
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    f"{settings.API_V1_STR}/openapi.json",
)


class RateLimitMiddleware:
    """纯 ASGI 限流中间件。

    刻意不继承 Starlette ``BaseHTTPMiddleware``：后者会把下游响应体包成一个
    缓冲流再重新发出，会破坏 ``StreamingResponse``（SSE）的分块终止，导致浏览器
    报 ``net::ERR_INCOMPLETE_CHUNKED_ENCODING``（内容能渲染，但终止 chunk 丢失）。
    纯 ASGI 实现对放行请求直接透传 ``scope/receive/send``，完全不接触响应流。
    """

    def __init__(self, app: ASGIApp, *, redis_client=None) -> None:
        self.app = app
        self.redis_client = redis_client or redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        if not settings.RATE_LIMIT_ENABLED or self._is_excluded(request.url.path):
            await self.app(scope, receive, send)
            return

        key = self._rate_limit_key(request)
        try:
            current = int(self.redis_client.incr(key))
            if current == 1:
                self.redis_client.expire(key, 60)
            ttl = int(self.redis_client.ttl(key))
            retry_after = ttl if ttl > 0 else 60
            if current > settings.RATE_LIMIT_PER_MINUTE:
                response = JSONResponse(
                    status_code=429,
                    content={"detail": "请求过于频繁，请稍后再试", "retry_after": retry_after},
                    headers={"Retry-After": str(retry_after)},
                )
                await response(scope, receive, send)
                return
        except Exception as exc:
            logger.warning("Rate limit skipped because Redis is unavailable: %s", exc)

        await self.app(scope, receive, send)

    @staticmethod
    def _is_excluded(path: str) -> bool:
        return path in EXCLUDED_PATHS

    def _rate_limit_key(self, request: Request) -> str:
        user_id = self._user_id_from_request(request)
        if user_id:
            return f"rate_limit:user:{user_id}"
        client_ip = request.client.host if request.client else "unknown"
        return f"rate_limit:ip:{client_ip}"

    @staticmethod
    def _user_id_from_request(request: Request) -> str | None:
        authorization = request.headers.get("Authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        except JWTError:
            return None
        subject = payload.get("sub")
        return str(subject) if subject else None
