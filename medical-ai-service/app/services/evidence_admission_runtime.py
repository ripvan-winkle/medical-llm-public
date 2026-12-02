from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any, TypeVar

from app.db.session import SessionLocal
from app.services.evidence_admission_service import release_evidence_admission

logger = logging.getLogger(__name__)
T = TypeVar('T')
_ACTIVE_WORKERS: set[asyncio.Task[Any]] = set()


def _observe(task: asyncio.Task[Any]) -> None:
    _ACTIVE_WORKERS.discard(task)
    if not task.cancelled():
        try:
            task.result()
        except Exception:
            logger.exception('Protected evidence worker failed')


def _release(attempt_id: str) -> None:
    with SessionLocal() as db:
        release_evidence_admission(db, attempt_id=attempt_id)


class AdmissionLease:
    def __init__(self, attempt_id: str) -> None:
        self.attempt_id = attempt_id
        self.worker_done = False
        self.consumer_done = False
        self.released = False
        self.lock = asyncio.Lock()

    async def _settle(self) -> None:
        if self.worker_done and self.consumer_done and not self.released:
            await asyncio.to_thread(_release, self.attempt_id)
            self.released = True

    async def mark_worker_done(self) -> None:
        async with self.lock:
            self.worker_done = True
            await self._settle()

    async def finish_consumer(self) -> None:
        async with self.lock:
            self.consumer_done = True
            await self._settle()


async def _run_admitted_call(attempt_id: str, execute: Callable[[], Awaitable[T]], timeout: float,
                             retain_on_success: bool) -> tuple[T, AdmissionLease]:
    lease = AdmissionLease(attempt_id)

    async def worker() -> T:
        try:
            result = await execute()
        except asyncio.CancelledError:
            raise
        except Exception:
            await lease.mark_worker_done()
            raise
        else:
            await lease.mark_worker_done()
            return result

    task = asyncio.create_task(worker())
    _ACTIVE_WORKERS.add(task)
    task.add_done_callback(_observe)
    try:
        result = await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except BaseException:
        await lease.finish_consumer()
        raise
    if not retain_on_success:
        await lease.finish_consumer()
    return result, lease


async def run_admitted_call(attempt_id: str, execute: Callable[[], Awaitable[T]], timeout: float) -> T:
    result, _ = await _run_admitted_call(attempt_id, execute, timeout, False)
    return result


async def run_admitted_call_for_publication(attempt_id: str, execute: Callable[[], Awaitable[T]],
                                            timeout: float) -> tuple[T, AdmissionLease]:
    return await _run_admitted_call(attempt_id, execute, timeout, True)


async def run_admitted_stream(lease: AdmissionLease, execute: Callable[[], AsyncGenerator[str, None]],
                              timeout: float, *, retain_for_publication: bool = False) -> AsyncGenerator[str, None]:
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    consumer_open = True
    completed = False

    async def worker() -> None:
        try:
            async for chunk in execute():
                if consumer_open:
                    await queue.put(('chunk', chunk))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await lease.mark_worker_done()
            await queue.put(('error', exc))
        else:
            await lease.mark_worker_done()
            await queue.put(('done', None))

    task = asyncio.create_task(worker())
    _ACTIVE_WORKERS.add(task)
    task.add_done_callback(_observe)
    deadline = asyncio.get_running_loop().time() + timeout
    try:
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError('Protected model call timed out; worker may still be active')
            kind, payload = await asyncio.wait_for(queue.get(), timeout=remaining)
            if kind == 'chunk':
                yield payload
            elif kind == 'error':
                raise payload
            else:
                completed = True
                break
    finally:
        consumer_open = False
        if not completed or not retain_for_publication:
            await lease.finish_consumer()
