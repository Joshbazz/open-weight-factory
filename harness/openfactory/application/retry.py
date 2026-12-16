"""Stage 7, retry: the judge sent the change back, and one builder session gets its findings.

    Change + Verdict  ->  one session, told what to fix and what to keep working  ->  RetryResult

A retry is not repaired the way a build is. If it leaves tests failing, or ends early with nothing changed, its
work is thrown away and one fresh session starts from the change as it was, told what went wrong the first time.
If that fails too, the change before the retry stands, and so does its verdict.

The old `retry` also ran its own gate and verdict. Here the round does the judging.
"""
from __future__ import annotations

from typing import Optional

from ..domain.notes import decisions_of, notes_view
from ..domain.prompts import Prompts
from ..domain.records import (Change, CheckResult, CiRun, GateRecord, RetryAttempt, RetryResult, SessionRequest,
                              Ticket, Verdict)
from ..ports import Checker
from .build import report_status
from .job import Job
from .tracing import stage
from .check import MAX_LISTED, check_only, plan_lines
from .review import FIX_LIMITS as RETRY_LIMITS

LEFT_RED = "it left tests failing that passed before it"
CARRIED_FAILED = ("every retry attempt ended early or left the gate red; the change before the retry was put "
                  "back and this is its verdict, not a new one")
MAX_RED_SHOWN = 25              # failing tests of the first attempt that the second is shown
CARRIED_UNCHANGED = "the retry changed nothing; this is the verdict before it, not a new one"


@stage("retry")
def retry(job: Job, change: Change, standing: CheckResult, verdict: Verdict,
          ci_failure: Optional[CiRun] = None) -> RetryResult:
    """`standing` is the check that stood when the verdict was given. `ci_failure` is the other way into a retry:
    the verdict was a pass and the repo's CI then failed."""
    ticket, notes, workspace = job.ticket, job.ports.notes, job.ports.workspace
    revision = change.revision + 1
    findings_sent = 0 if ci_failure else len(verdict.findings)

    # What the last check found right, so the retry can be told to keep it working.
    protected = what_to_protect(ticket, change, standing, verdict, job.ports.checker)
    notes.add("lab", "protect", **protected)

    # Up to two attempts. The second starts from the change as it was, told why the first was thrown away.
    instructions = first_instructions(job, verdict, ci_failure)
    attempts, held, gate = [], None, None
    for name in ("retry", "retryb"):
        if attempts:
            instructions += why_the_first_was_thrown_away(attempts[0], job.ports.prompts)
            workspace.replace(ticket, change.diff, revision)
        attempt, gate, held = one_attempt(job, name, instructions, change, revision)
        attempts.append(attempt)
        if held is not None:
            break

    nothing_new = held is None or held.diff == change.diff
    if nothing_new:
        # The change before the retry is put back, and its verdict will stand.
        workspace.replace(ticket, change.diff, revision)
        reason = CARRIED_FAILED if held is None else CARRIED_UNCHANGED
        return RetryResult(Change(revision, change.diff), tuple(attempts), gate=gate, carried_over=reason,
                           findings_sent=findings_sent)

    guard = what_was_kept(protected, job.ports.checker.test_list(gate.before))
    notes.add("lab", "guard", **guard)
    return RetryResult(held, tuple(attempts), gate=gate, guard=guard, findings_sent=findings_sent)


def one_attempt(job: Job, name: str, instructions: str, change: Change,
                revision: int) -> tuple[RetryAttempt, Optional[GateRecord], Optional[Change]]:
    """One retry session and the check of what it made. -> (the attempt, its check if it changed anything, and
    the change if it is to be kept: None means the attempt is thrown away)."""
    ticket, notes, workspace = job.ticket, job.ports.notes, job.ports.workspace
    request = SessionRequest(job.session(name), "retry", instructions + job.ports.prompts.decisions, RETRY_LIMITS,
                             start_diff=change.diff)
    session = job.ports.builder.run([request])[request.id]

    if session.diff.strip():
        new = workspace.replace(ticket, session.diff, revision)
    else:
        new = Change(revision, change.diff)
    notes.add(name, "decisions", part="", status=report_status(session.report), items=decisions_of(session.report))

    changed = new.diff != change.diff
    gate = check_only(job, new) if changed else None
    red = red_list(gate.before) if gate else ()

    if red:
        why = LEFT_RED
    elif session.ended_early and not changed:
        why = f"its session ended early ({session.reason}) and changed nothing"
    else:
        why = ""
    attempt = RetryAttempt(name, session, changed, red, why, new.diff)
    if why:
        return attempt, gate, None
    return attempt, gate, (gate.change if gate else new)


# -------------------------------------------------------------------------------------- what a retry is told


def first_instructions(job: Job, verdict: Verdict, ci_failure: Optional[CiRun]) -> str:
    """The plan in brief, what was found wrong, then the build notes as a retry is shown them."""
    prompts = job.ports.prompts
    plan = prompts.plan_note.format(plan=plan_lines(job.plan))
    what_is_wrong = prompts.retry.format(feedback=feedback(verdict, prompts, ci_failure))
    return plan + what_is_wrong + prompts.pitfalls + "\n" + notes_view(job.ports.notes.entries(), "retry")


def why_the_first_was_thrown_away(first: RetryAttempt, prompts: Prompts) -> str:
    failures = "\n".join(f"  {x}" for x in first.red[:MAX_RED_SHOWN]) or "  (none recorded)"
    return prompts.retry_again.format(why=first.why, failures=failures)


# -------------------------------------------------------------------------------------- what a retry is told


def feedback(verdict: Verdict, prompts: Prompts, ci_failure: Optional[CiRun] = None) -> str:
    """The judge's findings, its unmet criteria and any test it says was weakened: the factory's own wording.
    For a CI retry, the tests CI failed and the end of its log stand in place of the findings."""
    said = verdict.raw
    if ci_failure:
        failed = "\n".join(f"  {x}" for x in ci_failure.new_failures[:MAX_LISTED])
        lines = ["The change passed review, and then the repo's pull-request CI failed on it. These tests fail on "
                 "the change and not on the base:\n" + failed + prompts.ci_note.format(log=ci_failure.log)]
    else:
        lines = [f"Verifier summary: {said.get('summary', '')}"]
        lines += [f"- [{f.severity}] {f.where}: {f.detail}" for f in verdict.findings]

    unmet = [c for c in said.get("criteria", []) if c.get("status") != "met"]
    lines += [f"- criterion {c['status']}: {c['criterion']} ({c['evidence']})" for c in unmet]

    weakened = [x for x in said.get("test_edits", []) if x.get("judgement") == "weakens"]
    lines += [f"- test edit weakens a test: {x['file']}: {x['why']}" for x in weakened]
    return "\n".join(lines)


def red_list(check: CheckResult) -> tuple[str, ...]:
    """Every test a check left failing, from the suite and from the ticket's own check, once each."""
    own = check.own_check.failures if check.own_check else ()
    failing = tuple(sorted(set(check.new_failures) | set(own)))
    return failing + (("(the suite did not finish)",) if check.crashed else ())


# ------------------------------------------------------------------------- keeping what the last check found right


def what_to_protect(ticket: Ticket, change: Change, standing: CheckResult, verdict: Verdict,
                    checker: Checker) -> dict:
    """The criteria the judge called met, and the tests in the change's own test files that pass now.
    A retry fixes one thing and can break another; this is the list it is told to keep working."""
    met = [c for c in verdict.raw.get("criteria", []) if c.get("status") == "met"]
    passing = checker.test_list(standing).passed
    own_modules = test_modules_of(ticket, change)
    return {"criteria": [c.get("criterion", "")[:200] for c in met],
            "tests": sorted(test for test in passing if test.split("::")[0] in own_modules)}


def test_modules_of(ticket: Ticket, change: Change) -> set[str]:
    """The test files the change touches, as the suite names them: "app/tests/test_a.py" -> "tests.test_a"."""
    test_files = [f for f in change.files if "/tests/" in f and f.endswith(".py")]
    under_the_app = [f.split(f"{ticket.app}/", 1)[-1] for f in test_files]
    return {f.removesuffix(".py").replace("/", ".") for f in under_the_app}


def what_was_kept(protected: dict, now) -> dict:
    """After the retry: how many protected tests still pass, which are gone, which now fail. Counted, not
    enforced: a retry may replace a test on purpose (S24)."""
    tests = protected["tests"]
    return {"protected_tests": len(tests),
            "protected_criteria": len(protected["criteria"]),
            "still_passing": len([x for x in tests if x in now.passed]),
            "gone": [x for x in tests if x not in now.present],
            "failing": [x for x in tests if x in now.present and x not in now.passed]}
