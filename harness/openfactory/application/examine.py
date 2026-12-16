"""Use case: put a change that already exists in front of one part of the factory, and record what it says.

    the factory's own merged change, to the checks and the judge
        The control: it should pass. If it does not, the lab's checks or judge differ from the factory's, and
        no verdict here means what we think it means.
    a saved change with known defects, to the reviewers
        Do they find what is there? (the golden set)
    the same saved change, to the judge, again
        Does the judge give the same answer twice?

No builder writes anything and nothing is repaired or fixed: this measures the checks, the reviewers and the
judge, not the change. It is also how a different judge or a different reviewer model is tried against saved
verdicts.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from ..domain.records import Change, GateRecord, Plan, ReviewResult, Ticket, Verdict
from ..settings import RoundSettings
from .check import check
from .job import Job, Ports
from .judge import judge
from .review import review

CONTROL_REPORT = ("STATUS: done\nCHANGED: (the factory's merged change)\nTESTS: (control)\n"
                  "ACCEPTANCE: (control)\nBLOCKERS: none")
# No CI, no retry: the factory's change is put through the suite and the judge exactly once.
EXAMINE_SETTINGS = RoundSettings(review=False, ci_at_gate=False, ci_after_pass=False, ci_retry=False,
                                 max_retries=0)
ASK = ("check", "reviewers", "judge")


@dataclass(frozen=True)
class Examination:
    change: Change
    gate: Optional[GateRecord] = None
    reviewed: Optional[ReviewResult] = None
    verdict: Optional[Verdict] = None


def examine_change(ticket: Ticket, plan: Optional[Plan], diff: str, ports: Ports, name: str, ask: Sequence[str],
                   report: str = CONTROL_REPORT, settings: RoundSettings = EXAMINE_SETTINGS) -> Examination:
    """`ask` names who is asked, from "check", "reviewers", "judge". The judge needs the check; the reviewers need
    the plan, because there is one reviewer per plan part."""
    unknown = [a for a in ask if a not in ASK]
    if unknown or not ask:
        raise ValueError(f"ask one or more of {', '.join(ASK)}; got {', '.join(unknown) or 'nothing'}")
    if "judge" in ask and "check" not in ask:
        raise ValueError("the judge is given the check's result: ask for both")
    if "reviewers" in ask and plan is None:
        raise ValueError("the reviewers work one per plan part: a plan is needed")
    with ports.tracer.span("examine", ticket=ticket.id, round=name, ask=",".join(ask)) as span:
        seen = the_examination(Job(ticket, plan, ports, settings, name), diff, ask, report)
        span.set(verdict=seen.verdict.answer if seen.verdict else None,
                 green=seen.gate.before.green if seen.gate else None,
                 kept=len(seen.reviewed.kept) if seen.reviewed else None)
        return seen


def the_examination(job: Job, diff: str, ask: Sequence[str], report: str) -> Examination:
    ticket, ports, settings, store = job.ticket, job.ports, job.settings, job.ports.store
    change = ports.workspace.replace(ticket, diff, 1)
    store.save_change(change, f"## Part all\n\n{report}")

    gate = reviewed = verdict = None
    if "check" in ask:
        # The change is judged as it was: no stray file is tidied away, and a red check is recorded, not repaired.
        gate = GateRecord(change, check(ticket, change, ports.checker, settings.ci_at_gate))
        store.save_gate(gate)
    if "reviewers" in ask:
        reviewed = review(job, change)
        store.save_review(reviewed)
    if "judge" in ask:
        verdict = judge(job, change, gate.before, f"## Part all\n\n{report}", reviewed)
        store.save_verdict(change, verdict)
    return Examination(change, gate, reviewed, verdict)
