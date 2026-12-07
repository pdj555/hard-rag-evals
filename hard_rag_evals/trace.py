"""Step-level tracing, off unless a recorder is active.

The retriever, the reference agent, a few scripted agents and the grader call
event() at each step. With no recorder active, event() returns at once and
nothing is kept, so a normal run, a test or a grade is unchanged. Inside
record(), every event is appended in order with a nanosecond clock reading,
which scripts/build_site.py turns into the trace shown beside each answer.

    with trace.record() as rec:
        answer = agent.answer(query, corpus, budget)
        result = grade(case, answer)
    rec.events  # [{"kind": "retrieve.rank", "t_ns": ..., ...}, ...]
"""

import contextvars
import time
from contextlib import contextmanager

_ACTIVE: contextvars.ContextVar["Recorder | None"] = contextvars.ContextVar("hard_rag_evals_trace", default=None)


class Recorder:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self._t0 = time.perf_counter_ns()

    def add(self, kind: str, data: dict) -> None:
        self.events.append({"kind": kind, "t_ns": time.perf_counter_ns() - self._t0, **data})


def active() -> bool:
    return _ACTIVE.get() is not None


def event(kind: str, **data) -> None:
    rec = _ACTIVE.get()
    if rec is not None:
        rec.add(kind, data)


@contextmanager
def record():
    rec = Recorder()
    token = _ACTIVE.set(rec)
    try:
        yield rec
    finally:
        _ACTIVE.reset(token)
