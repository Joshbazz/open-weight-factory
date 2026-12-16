"""The round: one ticket, from a plan to PASS or FAIL.

    build -> do the parts fit? -> make green -> review and fix -> judge
          -> sent back? retry, judge again
          -> passed? run CI; if CI is red, one retry for that
          -> PASS or FAIL

Read `the_round` first: it is the whole order of events, one line per step. Each step below it is a few lines.
Every stage takes the job and returns a record. The round saves each record as it arrives, so a round that dies
leaves everything it had learned on disk.

This file decides only the order and when a retry is spent. What a stage does is in the file named after it.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

from ..domain import fit
from ..domain.records import (Attempt, BuildResult, Change, CheckResult, CiResult, CiRun, GateRecord, Outcome,
                              Plan, ReviewResult, Ticket, Verdict)
from ..domain.rules import decide, deciding_attempt
from ..domain.trace_facts import facts
from ..settings import RoundSettings
from .build import build
from .check import make_green
from .job import Job, Ports
from .judge import judge
from .retry import retry
from .review import fix, review


def run_round(ticket: Ticket, plan: Plan, ports: Ports, settings: RoundSettings, run_name: str) -> Outcome:
    """The way in. The whole round is one trace: this is its `round` span, each stage is a span under it, and
    each call a stage makes across a port is a span under that."""
    job = Job(ticket, plan, ports, settings, run_name)
    with ports.tracer.span("round", ticket=ticket.id, round=run_name, parts=len(plan.parts)) as span:
        outcome = the_round(job)
        span.set(**facts(outcome), revisions=outcome.decided_by)
        return outcome


def the_round(job: Job) -> Outcome:
    store = job.ports.store
    store.save_plan(job.plan)

    # 1. Build: one session per part of the plan, then the parts are joined into one change.
    built = build(job)
    store.save_build(built)
    if built.change.empty:
        return nothing_was_built(job, built)

    # 2. Do the parts fit each other? The suite cannot tell: each part's tests ran against stand-ins.
    misfits = misfits_between_the_parts(job, built)

    # 3. Make it green: the suite and CI, and one repair session if they are red.
    gate = make_green(job, built.change, "repair", misfits)
    store.save_gate(gate, built.assembly)

    # 4. Review and fix: the builder model checks its own work before the judge sees it.
    change, check, reviewed = review_and_fix(job, built, gate, misfits)

    # 5. Judge.
    verdict = judge(job, change, check, built.report, reviewed)
    store.save_verdict(change, verdict)
    attempts = [Attempt(change, check, verdict)]

    # 6. Sent back: retry, and judge what the retry made.
    retry_while_sent_back(job, attempts, reviewed)

    # 7. A pass is a PASS only with green CI. A pass that CI fails may spend the one retry on that failure.
    ci = ci_on_the_deciding_change(job, attempts)
    if a_ci_retry_is_due(job.settings, attempts, ci):
        ci = retry_for_ci(job, attempts, reviewed, ci)

    return finish(job, attempts, ci)


# ----------------------------------------------------------------------------------------------- the steps


def nothing_was_built(job: Job, built: BuildResult) -> Outcome:
    """No part changed anything. There is nothing to check or judge, so the round ends as a FAIL."""
    no_change = Verdict("no_change", suite_ok=False, gates_ok=False)
    return finish(job, [Attempt(built.change, verdict=no_change)], ci=None)


def misfits_between_the_parts(job: Job, built: BuildResult) -> list[str]:
    """Two checks, read from the joined code: does each part provide what the plan promised the others, and does
    every name one module uses on another exist there? Both lists go to the notes and the run's records."""
    code = job.ports.workspace
    promised = fit.interface_misfits(code, job.ticket.app, job.plan)
    names = fit.fit_misfits(code, built.change.files)
    job.ports.notes.add("lab", "interface_check", misfits=promised)
    job.ports.notes.add("lab", "fit_check", misfits=names)
    job.ports.store.save_misfits(promised, names)
    return promised + names


def review_and_fix(job: Job, built: BuildResult, gate: GateRecord,
                   misfits: list[str]) -> tuple[Change, CheckResult, Optional[ReviewResult]]:
    """-> the change the judge will see, the check that stands for it, and what the reviewers found.

    With review switched off, that is the change as the gate left it. With it on, one reviewer per part reads
    the change, one fix session gets what they found, and the fix is kept only if it leaves the change green."""
    if not job.settings.review:
        return gate.change, gate.result, None

    reviewed = review(job, gate.change)
    job.ports.store.save_review(reviewed)

    def misfits_after_the_fix(fixed_change: Change) -> list[str]:
        """The name check again, on the fixed code. Only when the first check found something to recheck."""
        return fit.fit_misfits(job.ports.workspace, fixed_change.files) if misfits else []

    # A fix may need a repair of its own. The gate's repair, if there was one, already used the name "repair".
    repair_name = "repairb" if gate.repaired else "repair"
    fixed = fix(job, gate.change, reviewed.kept, repair=repair_name, misfits_of=misfits_after_the_fix)
    job.ports.store.save_fix(fixed, built.assembly)

    the_fix_was_kept = fixed.gate is not None and not fixed.reverted
    if the_fix_was_kept:
        return fixed.change, fixed.gate.result, reviewed
    return gate.change, gate.result, reviewed


def retry_while_sent_back(job: Job, attempts: list[Attempt], reviewed: Optional[ReviewResult]) -> None:
    """Adds an attempt to `attempts` for each retry. Stops when the verdict is no longer "fix", when the retries
    allowed are used up, or when a retry left nothing new to judge."""
    while attempts[-1].verdict.answer == "fix" and len(attempts) <= job.settings.max_retries:
        attempts.append(retry_and_judge(job, attempts[-1], reviewed))
        if attempts[-1].verdict.carried_over:
            break


def a_ci_retry_is_due(settings: RoundSettings, attempts: list[Attempt], ci: Optional[CiRun]) -> bool:
    """CI ran and is red, the switch is on, and the round's one retry has not been spent on a verdict."""
    ci_is_red = ci is not None and not ci.green
    retry_unspent = len(attempts) == 1 and settings.max_retries >= 1
    return settings.ci_retry and ci_is_red and retry_unspent


def retry_for_ci(job: Job, attempts: list[Attempt], reviewed: Optional[ReviewResult],
                 ci: CiRun) -> Optional[CiRun]:
    """One retry session, told what CI failed on. -> CI's result on whichever change now decides the round.

    The outcome as it stood before this retry is saved first, beside the final one. If the retry changed nothing,
    no attempt is added and the red CI result stands."""
    before = decide(attempts, CiResult(ci.green, ci.jobs), job.settings.ci_after_pass)
    job.ports.store.save_outcome(before, before_ci_retry=True)

    again = retry_and_judge(job, attempts[0], reviewed, ci_failure=ci)
    if again.verdict.carried_over:
        return ci
    attempts.append(again)
    return ci_on_the_deciding_change(job, attempts)


def retry_and_judge(job: Job, last: Attempt, reviewed: Optional[ReviewResult],
                    ci_failure: Optional[CiRun] = None) -> Attempt:
    """One retry of `last`, and a verdict on what it made. `ci_failure` is set when CI, not the judge, sent
    it back."""
    tried = retry(job, last.change, last.check, last.verdict, ci_failure)
    job.ports.store.save_retry(tried)

    if tried.carried_over:
        # Nothing new to judge: the earlier verdict stands, marked as carried over, at no cost.
        check = last.check
        verdict = replace(last.verdict, usd=0, carried_over=tried.carried_over)
    else:
        check = tried.gate.before
        report = tried.attempts[-1].session.report
        verdict = judge(job, tried.change, check, report, reviewed)

    job.ports.store.save_verdict(tried.change, verdict)
    return Attempt(tried.change, check, verdict)


def ci_on_the_deciding_change(job: Job, attempts: list[Attempt]) -> Optional[CiRun]:
    """CI on the change whose verdict decides the round, when that verdict was a pass. None when CI is not
    required or the verdict was not a pass. CI keeps its result per diff, so a change it already saw at the
    gate costs nothing."""
    deciding = deciding_attempt(attempts)
    if not job.settings.ci_after_pass or not deciding.verdict.passed:
        return None
    return job.ports.checker.ci(job.ticket, deciding.change)


def finish(job: Job, attempts: list[Attempt], ci: Optional[CiRun]) -> Outcome:
    """The outcome rule (domain/rules.py) applied to everything the round learned, and saved."""
    ci_result = CiResult(ci.green, ci.jobs) if ci is not None else None
    outcome = decide(attempts, ci_result, job.settings.ci_after_pass)
    job.ports.store.save_outcome(outcome)
    return outcome
