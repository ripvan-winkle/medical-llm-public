from __future__ import annotations

from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps
from time import monotonic
from typing import Any

_active_trace: ContextVar[dict[str, Any] | None] = ContextVar('retrieval_trace', default=None)


@contextmanager
def capture_trace():
    """Capture retrieval timings without entering the answer-generation path."""
    trace = dict(
        scope=None,
        candidate_count=None,
        reranked_count=None,
        selected_count=None,
        durations_ms={},
        fallback_reason=None,
        degradations=[],
    )
    token = _active_trace.set(trace)
    try:
        yield trace
    finally:
        _active_trace.reset(token)


def record_stage(stage: str, started: float, *, count: int | None = None) -> None:
    trace = _active_trace.get()
    if trace is None:
        return
    trace['durations_ms'][stage] = trace['durations_ms'].get(stage, 0) + (monotonic() - started) * 1000
    if count is not None:
        key = {'retrieval': 'candidate_count', 'rerank': 'reranked_count'}[stage]
        trace[key] = (trace[key] or 0) + count


def record_scope(collection: str | None) -> None:
    if (trace := _active_trace.get()) is not None:
        trace['scope'] = 'selected_collection' if collection else 'permitted_knowledge_base'


def record_degradation(reason: str) -> None:
    if (trace := _active_trace.get()) is not None and reason not in trace['degradations']:
        trace['degradations'].append(reason)


def traced_plan(fn):
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        trace = dict(scope=None, candidate_count=None, reranked_count=None, selected_count=None,
                     durations_ms={}, fallback_reason=None, degradations=[])
        token = _active_trace.set(trace)
        started = monotonic()
        try:
            plan = await fn(*args, **kwargs)
            trace['selected_count'] = len(plan.citations)
            trace['fallback_reason'] = plan.fallback_reason
            trace['durations_ms']['planning'] = (monotonic() - started) * 1000
            plan.retrieval_summary = trace
            return plan
        finally:
            _active_trace.reset(token)
    return wrapped
