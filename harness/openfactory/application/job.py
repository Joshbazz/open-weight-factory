"""A job: one ticket's round in progress, and everything a stage needs to do its part of it.

Every stage takes a Job first. It carries the ticket and its plan, the ports (the outside world, handed in), the
round's settings, and the round's name, from which every session's id is made.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..domain.prompts import Prompts
from ..domain.records import Plan, Ticket
from ..ports import Builder, Checker, Judge, Notes, RunStore, Tracer, Workspace
from ..settings import RoundSettings
from .tracing import NoTrace


@dataclass(frozen=True)
class Ports:
    """Everything outside the application, handed in. Swap one and no stage changes."""
    builder: Builder            # the open-weight model on the pod
    checker: Checker            # the suite, the ticket's own check, CI
    judge: Judge                # the verifier
    workspace: Workspace        # the repo with the change applied
    store: RunStore             # the round's records
    notes: Notes                # the build notes
    prompts: Prompts            # the texts sessions are told
    tracer: Tracer = field(default_factory=NoTrace)     # the audit trail of what ran


@dataclass(frozen=True)
class Job:
    ticket: Ticket
    plan: Optional[Plan]        # None when a change is only examined: nothing is built from a plan
    ports: Ports
    settings: RoundSettings
    name: str                   # "t-12-d3"

    def session(self, what: str) -> str:
        """The id of one of this round's sessions: "t-12-d3-a", "t-12-d3-repair", ..."""
        return f"{self.name}-{what}"

    @property
    def planned_files(self) -> list[str]:
        return [f for p in self.plan.parts for f in p.write_files] if self.plan else []
