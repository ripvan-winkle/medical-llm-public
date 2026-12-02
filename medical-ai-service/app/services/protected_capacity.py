"""Process-local execution slots for protected calls."""

from __future__ import annotations

import os
import threading
import uuid
from contextlib import contextmanager

from app.core.config import settings

class CapacityUnavailable(RuntimeError):
    pass


class ProtectedCapacity:
    def __init__(self, size: int):
        if type(size) is not int or not 0 < size <= 64:
            raise ValueError("invalid protected capacity")
        self._semaphore = threading.BoundedSemaphore(size)
        self._lock = threading.Lock()
        self._active: set[str] = set()
        self._pid = os.getpid()
        self.process_id = "process-" + uuid.uuid4().hex

    def owns(self, token: str) -> bool:
        with self._lock:
            return os.getpid() == self._pid and token in self._active

    @contextmanager
    def acquire(self):
        if os.getpid() != self._pid or not self._semaphore.acquire(blocking=False):
            raise CapacityUnavailable("protected execution capacity unavailable")
        token = "slot-" + uuid.uuid4().hex
        with self._lock:
            self._active.add(token)
        try:
            yield token
        finally:
            with self._lock:
                self._active.discard(token)
            self._semaphore.release()


_capacity_lock = threading.Lock()
_capacity: ProtectedCapacity | None = None
_capacity_pid: int | None = None


def protected_chat_capacity() -> ProtectedCapacity:
    global _capacity, _capacity_pid
    with _capacity_lock:
        pid = os.getpid()
        if _capacity is None or _capacity_pid != pid:
            _capacity = ProtectedCapacity(settings.PROTECTED_RAG_CAPACITY)
            _capacity_pid = pid
        return _capacity
