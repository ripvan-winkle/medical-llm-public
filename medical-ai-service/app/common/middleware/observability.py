from __future__ import annotations

import logging
from time import perf_counter

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.common.metrics_store import MetricsStore

logger = logging.getLogger(__name__)


class ObservabilityMiddleware:
    def __init__(self, app: ASGIApp, *, store: MetricsStore) -> None:
        self.app = app
        self.store = store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started_at = perf_counter()
        status_code = 500
        recorded = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, recorded
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            elif message["type"] == "http.response.body" and not recorded and not message.get("more_body", False):
                recorded = True
                self._record(scope=scope, status_code=status_code, duration_ms=(perf_counter() - started_at) * 1000)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if not recorded:
                self._record(scope=scope, status_code=500, duration_ms=(perf_counter() - started_at) * 1000)
            raise

    def _record(self, *, scope: Scope, status_code: int, duration_ms: float) -> None:
        route = scope.get("route")
        route_path = getattr(route, "path", None)
        path = route_path or scope.get("path") or "unknown"
        method = str(scope.get("method", "GET")).upper()
        try:
            self.store.record(
                path=path,
                method=method,
                status_code=status_code,
                duration_ms=duration_ms,
            )
        except Exception as exc:
            logger.warning("Observability metric record skipped: %s", exc)
