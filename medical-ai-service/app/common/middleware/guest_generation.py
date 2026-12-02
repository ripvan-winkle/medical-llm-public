import asyncio
import contextlib
import logging
import threading
import time
from app.core.config import settings
from app.db.session import SessionLocal
from app.services.guest_access_service import release_generation, renew_generation

logger = logging.getLogger(__name__)


class GuestGenerationMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        loop = asyncio.get_running_loop()
        task = asyncio.create_task(self.app(scope, receive, send))
        stopped = threading.Event()

        def heartbeat():
            last_renewed = time.monotonic()
            while not stopped.wait(1):
                token = scope.get("state", {}).get("guest_generation_token")
                if not token or time.monotonic() - last_renewed < settings.GUEST_LEASE_SECONDS / 3:
                    continue
                try:
                    with SessionLocal() as db:
                        if not renew_generation(db, token):
                            raise RuntimeError("Guest generation lease lost")
                    last_renewed = time.monotonic()
                except Exception:
                    logger.exception("Guest generation lease renewal failed")
                    loop.call_soon_threadsafe(task.cancel)
                    return

        # Cold model loading can block the event loop; leases must still be renewed.
        worker = threading.Thread(target=heartbeat, daemon=True)
        worker.start()
        try:
            await task
        finally:
            stopped.set()
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            token = scope.get("state", {}).get("guest_generation_token")
            if token:
                try:
                    with SessionLocal() as db:
                        release_generation(db, token)
                except Exception:
                    logger.exception("Guest generation lease release failed")
