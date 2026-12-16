"""Use case: run a saved round again and say whether it ends the same way.

The pod, the suite, CI and the judge are answered from the saved round's own records, so this needs no pod and no
model. It is how a change to the harness is checked before any GPU time is spent on it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..domain.records import Outcome, Plan, Ticket
from ..ports import RunStore
from ..settings import RoundSettings
from .job import Ports
from .round import run_round


@dataclass(frozen=True)
class ReplayReport:
    replayed: Outcome
    saved: Optional[Outcome]        # None when the saved round never reached an outcome

    @property
    def same(self) -> bool:
        """Both passed or both failed, decided by the same revision. Never true when nothing was saved."""
        if self.saved is None:
            return False
        return (self.replayed.passed, self.replayed.decided_by) == (self.saved.passed, self.saved.decided_by)


def replay_round(ticket: Ticket, plan: Plan, ports: Ports, settings: RoundSettings, run_name: str,
                 saved: RunStore) -> ReplayReport:
    """`ports` must answer from the saved round (bootstrap.replay_ports builds them)."""
    return ReplayReport(replayed=run_round(ticket, plan, ports, settings, run_name), saved=saved.outcome())
