"""Tracing at the boundary: a wrapper around a port's adapter that makes every call through it a span.

The stages are traced from inside the core. Everything that leaves the core is traced here, one layer out, so
no adapter has tracing code in it and none can be forgotten: a session on the pod, a suite run, a CI run, a
verdict, a git join, an ssh command during setup.
"""
from __future__ import annotations

from pathlib import Path

from ...domain.trace_facts import facts
from .agent_programs import DSH, AgentProgram


class Traced:
    """Wraps any adapter: each method named in `calls` becomes a span called "<port>.<method>". The records passed
    in and the record returned give its attributes."""

    def __init__(self, inner, tracer, port: str, calls: tuple[str, ...]):
        self._inner, self._tracer, self._port, self._calls = inner, tracer, port, calls

    def __getattr__(self, name):
        target = getattr(self._inner, name)
        if name not in self._calls:
            return target

        def call(*args, **kwargs):
            given = {}
            for arg in args:
                given.update(facts(arg))
                is_a_pod_command = isinstance(arg, str) and name in ("run", "start", "push", "pull")
                if is_a_pod_command:
                    given.setdefault("command", arg[:160])              # say which, briefly
            with self._tracer.span(f"{self._port}.{name}", **given) as span:
                result = target(*args, **kwargs)
                span.set(**{f"out.{k}": v for k, v in facts(result).items()})
                if hasattr(result, "returncode"):
                    span.set(returncode=result.returncode)
                return result
        return call


class TracedBuilder:
    """The Builder, traced: one span for the batch, one under it per session with the pod's own start and end, and
    under each session its steps and tool calls, read from the event log the pod's agent program wrote."""

    def __init__(self, inner, tracer, agent: AgentProgram = DSH):
        self.inner, self.tracer, self.agent = inner, tracer, agent

    def run(self, requests):
        roles = ",".join(sorted({request.role for request in requests}))
        with self.tracer.span("builder.run", sessions=len(requests), roles=roles) as batch:
            results = self.inner.run(requests)
            for request in requests:
                result = results[request.id]
                # The session's own clock, as the pod recorded it; the batch's start when it recorded none.
                started = result.started or batch.started
                ended = result.ended or started + result.seconds
                came_back = {f"out.{key}": value for key, value in facts(result).items()}
                session = self.tracer.add("session", started, ended, **facts(request), **came_back)

                has_events = bool(result.folder) and bool(self.agent.events_file)
                events = Path(result.folder) / self.agent.events_file if has_events else None
                for name, step_started, step_ended, attributes in self.agent.read_steps(events):
                    self.tracer.add(name, step_started, step_ended, parent=session, session=request.id, **attributes)
            return results
