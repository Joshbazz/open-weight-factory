"""Tracing, as the application speaks it: every use case and every stage is a span.

The core does not import OpenTelemetry and does not know where spans go. It asks a Tracer (a port) for a span,
says what happened, and the adapter behind the port decides the rest: the ids, the clock, the file, an exporter.
So the trail starts at the first thing that calls a use case and ends when it returns, across every stage here;
and every call that leaves the core is traced one layer out, by a wrapper around its port
(adapters/outbound/traced.py).
"""
from __future__ import annotations

from contextlib import contextmanager
from functools import wraps

from ..domain.trace_facts import facts


class NoSpan:
    id = ""

    def set(self, **attributes) -> None:
        pass


class NoTrace:
    """Tracing switched off: every span is a no-op. What a Job has when nothing else is given."""
    trace_id = ""

    @contextmanager
    def span(self, name: str, /, **attributes):
        yield NoSpan()

    def add(self, name: str, started: float, ended: float, parent=None, **attributes) -> str:
        return ""

    def traceparent(self) -> str:
        return ""


def stage(name: str):
    """A stage of the round is one span, "stage.<name>". What it was given and what it returned are its attributes
    (domain/trace_facts.py); an exception marks it failed and goes on up. The prefix keeps a stage apart from the
    factory's own step spans (build, verify, retry), which the same file can hold."""
    def wrap(fn):
        @wraps(fn)
        def traced(job, *args, **kwargs):
            given = {}
            for arg in args:
                given.update({f"in.{k}": v for k, v in facts(arg).items()})
            with job.ports.tracer.span(f"stage.{name}", ticket=job.ticket.id, round=job.name, **given) as span:
                result = fn(job, *args, **kwargs)
                span.set(**facts(result))
                return result
        return traced
    return wrap
