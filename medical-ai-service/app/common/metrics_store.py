from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any


@dataclass(slots=True)
class RequestMetric:
    path: str
    method: str
    status_code: int
    duration_ms: float
    created_at: datetime


class MetricsStore(ABC):
    @abstractmethod
    def record(self, *, path: str, method: str, status_code: int, duration_ms: float, created_at: datetime | None = None) -> None:
        raise NotImplementedError

    def record_stage(self, *, stage: str, duration_ms: float) -> None:
        self.record(path=f"stage:{stage}", method="STAGE", status_code=200, duration_ms=duration_ms)

    @abstractmethod
    def snapshot(self, *, window_minutes: int = 15) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def purge_older_than(self, *, days: int) -> int:
        raise NotImplementedError


class InMemoryMetricsStore(MetricsStore):
    def __init__(self, *, capacity: int = 5000) -> None:
        self._items: deque[RequestMetric] = deque(maxlen=max(capacity, 1))
        self._lock = Lock()

    def record(self, *, path: str, method: str, status_code: int, duration_ms: float, created_at: datetime | None = None) -> None:
        metric = RequestMetric(
            path=path,
            method=method.upper(),
            status_code=int(status_code),
            duration_ms=float(duration_ms),
            created_at=_normalize_datetime(created_at),
        )
        with self._lock:
            self._items.append(metric)

    def snapshot(self, *, window_minutes: int = 15) -> dict[str, Any]:
        cutoff = datetime.now(UTC) - timedelta(minutes=max(window_minutes, 1))
        with self._lock:
            rows = [item for item in self._items if item.created_at >= cutoff]
        return _build_snapshot(rows, window_minutes=window_minutes)

    def purge_older_than(self, *, days: int) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=max(days, 0))
        with self._lock:
            before = len(self._items)
            kept = [item for item in self._items if item.created_at >= cutoff]
            self._items = deque(kept, maxlen=self._items.maxlen)
            return before - len(self._items)


class SqliteMetricsStore(MetricsStore):
    def __init__(self, *, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._ensure_schema()

    def record(self, *, path: str, method: str, status_code: int, duration_ms: float, created_at: datetime | None = None) -> None:
        timestamp = _normalize_datetime(created_at).isoformat()
        with self._lock, sqlite3.connect(self._path) as connection:
            connection.execute(
                """
                INSERT INTO request_metrics(path, method, status_code, duration_ms, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (path, method.upper(), int(status_code), float(duration_ms), timestamp),
            )
            connection.commit()

    def snapshot(self, *, window_minutes: int = 15) -> dict[str, Any]:
        cutoff = (datetime.now(UTC) - timedelta(minutes=max(window_minutes, 1))).isoformat()
        with self._lock, sqlite3.connect(self._path) as connection:
            rows = connection.execute(
                """
                SELECT path, method, status_code, duration_ms, created_at
                FROM request_metrics
                WHERE created_at >= ?
                ORDER BY created_at ASC
                """,
                (cutoff,),
            ).fetchall()
        metrics = [
            RequestMetric(
                path=row[0],
                method=row[1],
                status_code=int(row[2]),
                duration_ms=float(row[3]),
                created_at=_normalize_datetime(datetime.fromisoformat(row[4])),
            )
            for row in rows
        ]
        return _build_snapshot(metrics, window_minutes=window_minutes)

    def purge_older_than(self, *, days: int) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=max(days, 0))).isoformat()
        with self._lock, sqlite3.connect(self._path) as connection:
            cursor = connection.execute(
                "DELETE FROM request_metrics WHERE created_at < ?",
                (cutoff,),
            )
            connection.commit()
            return int(cursor.rowcount or 0)

    def _ensure_schema(self) -> None:
        with self._lock, sqlite3.connect(self._path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS request_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL,
                    method TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    duration_ms REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_request_metrics_created_at
                ON request_metrics(created_at)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_request_metrics_endpoint
                ON request_metrics(path, method, created_at)
                """
            )
            connection.commit()


def build_metrics_store(*, backend: str, sqlite_path: str | Path, memory_capacity: int) -> MetricsStore:
    backend_key = backend.strip().lower()
    if backend_key == "sqlite":
        return SqliteMetricsStore(path=sqlite_path)
    if backend_key == "memory":
        return InMemoryMetricsStore(capacity=memory_capacity)
    raise ValueError(f"Unsupported metrics store backend: {backend}")


def _build_snapshot(items: list[RequestMetric], *, window_minutes: int) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[RequestMetric]] = {}
    for item in items:
        grouped.setdefault((item.path, item.method), []).append(item)

    endpoints = []
    total_errors = 0
    total_duration = 0.0
    for (path, method), rows in sorted(grouped.items()):
        durations = sorted(row.duration_ms for row in rows)
        error_count = sum(1 for row in rows if row.status_code >= 400)
        total_errors += error_count
        total_duration += sum(durations)
        endpoints.append(
            {
                "path": path,
                "method": method,
                "call_count": len(rows),
                "error_count": error_count,
                "error_rate": round(error_count / len(rows), 4),
                "p50_ms": round(_percentile(durations, 0.5), 2),
                "p95_ms": round(_percentile(durations, 0.95), 2),
                "last_seen_at": rows[-1].created_at.isoformat(),
            }
        )

    total_requests = len(items)
    stage_items = [item for item in items if item.method == "STAGE" and item.path.startswith("stage:")]
    stages = []
    for stage in sorted({item.path.removeprefix("stage:") for item in stage_items}):
        durations = sorted(item.duration_ms for item in stage_items if item.path == f"stage:{stage}")
        stages.append({"stage": stage, "call_count": len(durations), "avg_duration_ms": round(sum(durations) / len(durations), 2), "p50_ms": round(_percentile(durations, 0.5), 2), "p95_ms": round(_percentile(durations, 0.95), 2)})
    return {
        "window_minutes": window_minutes,
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": {
            "total_requests": total_requests,
            "error_count": total_errors,
            "error_rate": round(total_errors / total_requests, 4) if total_requests else 0.0,
            "avg_duration_ms": round(total_duration / total_requests, 2) if total_requests else 0.0,
            "unique_endpoints": len(endpoints),
        },
        "endpoints": endpoints,
        "stages": stages,
    }


def _percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    index = max(0, min(len(values) - 1, int(round((len(values) - 1) * ratio))))
    return values[index]


def _normalize_datetime(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
