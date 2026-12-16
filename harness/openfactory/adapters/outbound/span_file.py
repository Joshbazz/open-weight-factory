"""The Tracer: spans in OpenTelemetry's data model, written one JSON row per span as each one ends.

    trace id     32 hex, one per command: everything a `round` does is one trace
    span id      16 hex; a span's parent is whichever span was open when it started
    row shape    the columns of the production factory's span table, so a lab trace and a factory trace are read
                 by the same queries: trace_id, span_id, parent_span_id, service, name, started_at, ended_at,
                 duration_ms, status, status_message, attributes, events

Nothing is sent anywhere. An exporter (OTLP, or a load into a database) would be another adapter reading the
same rows. `traceparent()` is the W3C header for the open span, for handing the trace to another process.
"""
from __future__ import annotations

import datetime as dt
import json
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

SERVICE = "openfactory"


class Span:
    def __init__(self, trace_id: str, parent: str, name: str, attributes: dict):
        self.trace_id, self.id, self.parent, self.name = trace_id, secrets.token_hex(8), parent, name
        self.attributes, self.started, self.status, self.message = dict(attributes), time.time(), "ok", None

    def set(self, **attributes) -> None:
        self.attributes.update(attributes)


class SpanFile:
    def __init__(self, path: Path, on_edge: Optional[Callable[..., None]] = None, service: str = SERVICE):
        self.path, self.service, self.on_edge = Path(path), service, on_edge
        self.trace_id = secrets.token_hex(16)
        # The spans not yet ended, innermost last, one list per thread: prepare-pod checks suites on several threads
        # at once (12-01). A thread with nothing open of its own takes its parent from the thread that made this file.
        self._open_by_thread: dict[int, list] = {}
        self._first_thread = threading.get_ident()
        self._writing = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def span(self, name: str, /, **attributes):
        span = Span(self.trace_id, self._open_now(), name, attributes)
        self.open.append(span)        # this thread's list
        self._edge(span, "start")
        try:
            yield span
        except BaseException as error:                      # the failure is on the span; the caller still gets it
            span.status, span.message = "error", f"{type(error).__name__}: {error}"[:500]
            raise
        finally:
            self.open.pop()
            self._write(span.id, span.parent, span.name, span.started, time.time(), span.attributes, span.status,
                        span.message)
            self._edge(span, "end")

    def add(self, name: str, started: float, ended: float, parent: str = None, **attributes) -> str:
        """A span for something that already happened elsewhere, with its own clock: a session on the pod, a step
        inside it. Its parent is `parent`, or the span open now."""
        span_id = secrets.token_hex(8)
        its_parent = parent if parent is not None else self._open_now()
        self._write(span_id, its_parent, name, started, ended, attributes, "ok", None)
        return span_id

    def traceparent(self) -> str:
        """The W3C header: version, trace id, the open span's id (zeros when none is open), sampled."""
        return f"00-{self.trace_id}-{self._open_now() or '0' * 16}-01"

    @property
    def open(self) -> list:
        """This thread's spans not yet ended, innermost last."""
        return self._open_by_thread.setdefault(threading.get_ident(), [])

    def _open_now(self) -> str:
        """The id of the innermost open span on this thread, else on the first thread, or "" when none is open."""
        for spans in (self.open, self._open_by_thread.get(self._first_thread, [])):
            if spans:
                return spans[-1].id
        return ""

    def _write(self, span_id, parent, name, started, ended, attributes, status, message) -> None:
        iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
        row = {"trace_id": self.trace_id,
               "span_id": span_id,
               "parent_span_id": parent or None,
               "service": self.service,
               "name": name,
               "started_at": iso(started),
               "ended_at": iso(ended),
               "duration_ms": round((ended - started) * 1000, 3),
               "status": status,
               "status_message": message,
               "attributes": {key: value for key, value in attributes.items() if value is not None},
               "events": []}
        with self._writing, self.path.open("a") as file:
            file.write(json.dumps(row, default=str) + "\n")

    def _edge(self, span: Span, phase: str) -> None:
        """The round's timeline is the same spans, as one line when each starts and ends: what `status` reads.
        An end line carries the span's small attributes; long text stays in the span file."""
        if not self.on_edge:
            return
        is_small = lambda value: isinstance(value, (bool, int, float)) or (isinstance(value, str) and len(value) < 80)
        small = {key: value for key, value in span.attributes.items() if is_small(value)} if phase == "end" else {}
        failed = {"error": span.message} if span.status == "error" else {}
        try:
            self.on_edge(span.name, phase, **small, **failed)
        except OSError:
            pass                                            # a timeline line must never break a round


def read_spans(path: Path) -> list[dict]:
    """The rows of a span file, or [] when it is not there."""
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
