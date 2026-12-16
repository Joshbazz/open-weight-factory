"""What a span says about a record. Pure: a record in, a flat dict of small values out.

Every stage and every call across a port is a span. Its attributes are the facts a person debugging would ask
for first: how many, how long, green or red, what it cost. Never a diff, a prompt or a report: those are in the
run folder, and a span names them, it does not carry them.
"""
from __future__ import annotations

from .records import (BuildResult, Change, CheckResult, CiRun, FixResult, GateRecord, JudgeCase, Outcome, OwnCheck,
                      PlanDraft, RetryResult, ReviewResult, SessionRequest, SessionResult, SuiteRun, Ticket, Verdict)


def facts(record) -> dict:
    """The attributes for one record; {} for anything this does not know."""
    say = FACTS_OF.get(type(record))
    return say(record) if say else {}


def of_a_ticket(ticket: Ticket) -> dict:
    return {"ticket": ticket.id, "base": ticket.base[:12]}


def of_a_judge_case(case: JudgeCase) -> dict:
    return {**facts(case.ticket), **facts(case.change), "check_green": case.check.green}


def of_a_change(change: Change) -> dict:
    return {"revision": change.revision, "files": len(change.files), "diff_chars": len(change.diff)}


def of_a_session_request(request: SessionRequest) -> dict:
    return {"session": request.id,
            "role": request.role,
            "timeout_s": request.limits.timeout_s,
            "instructions_chars": len(request.instructions)}


def of_a_session_result(result: SessionResult) -> dict:
    return {"session": result.id,
            "exit_code": result.exit_code,
            "reason": result.reason,
            "seconds": result.seconds,
            "timed_out": result.timed_out,
            "stopped": result.stopped_reason,
            "diff_chars": len(result.diff)}


def of_a_suite_run(run: SuiteRun) -> dict:
    return {"tests_run": run.tests_run,
            "new_failures": len(run.new_failures),
            "crashed": run.crashed,
            "seconds": run.seconds}


def of_an_own_check(own: OwnCheck) -> dict:
    return {"failures": len(own.failures)}


def of_a_ci_run(ci: CiRun) -> dict:
    return {"green": ci.green,
            "new_failures": len(ci.new_failures),
            "jobs": ",".join(f"{job}={result}" for job, result in sorted(ci.jobs.items()))}


def of_a_check(check: CheckResult) -> dict:
    return {"green": check.green,
            "tests_run": check.tests_run,
            "new_failures": len(check.new_failures),
            "ci_failures": len(check.ci_failures),
            "crashed": check.crashed,
            "repaired": check.repaired}


def of_a_build(built: BuildResult) -> dict:
    return {"parts": len(built.sessions),
            "started_twice": len(built.first_tries),
            "conflicts": built.assembly.conflicts,
            "same_file": len(built.assembly.same_file),
            **facts(built.change)}


def of_a_gate(gate: GateRecord) -> dict:
    return {"green": gate.result.green,
            "repaired": gate.repaired,
            "new_failures_before": len(gate.before.new_failures),
            "misfits": len(gate.misfits),
            "stray_files_removed": len(gate.tidying.removed)}


def of_a_review(reviewed: ReviewResult) -> dict:
    return {"kept": len(reviewed.kept),
            "dropped": len(reviewed.dropped),
            "duplicates": len(reviewed.duplicates),
            "reviewers": len(reviewed.sessions)}


def of_a_fix(fixed: FixResult) -> dict:
    said = list(fixed.outcomes.values())
    return {"sent": fixed.sent,
            "changed": fixed.changed,
            "reverted": fixed.reverted,
            "fixed": said.count("fixed"),
            "not_reproduced": said.count("not_reproduced")}


def of_a_verdict(verdict: Verdict) -> dict:
    return {"verdict": verdict.answer,
            "findings": len(verdict.findings),
            "suite_ok": verdict.suite_ok,
            "gates_ok": verdict.gates_ok,
            "holdouts_passed": verdict.holdouts_passed,
            "holdouts_total": verdict.holdouts_total,
            "usd": verdict.usd,
            "carried_over": bool(verdict.carried_over)}


def of_a_retry(tried: RetryResult) -> dict:
    return {"attempts": len(tried.attempts),
            "held": not tried.carried_over,
            "findings_sent": tried.findings_sent,
            **facts(tried.change)}


def of_an_outcome(outcome: Outcome) -> dict:
    return {"passed": outcome.passed, "outcome": outcome.label, "decided_by_revision": outcome.decided_by}


def of_a_plan_draft(draft: PlanDraft) -> dict:
    said = draft.usage
    return {"planner": said.get("planner"), "model": said.get("model"), "parts": len(draft.plan.get("shards", [])),
            "usd": said.get("usd"), "turns": said.get("num_turns"), "seconds": said.get("duration_s"),
            "is_error": said.get("is_error")}


FACTS_OF = {Ticket: of_a_ticket,
            PlanDraft: of_a_plan_draft,
            JudgeCase: of_a_judge_case,
            Change: of_a_change,
            SessionRequest: of_a_session_request,
            SessionResult: of_a_session_result,
            SuiteRun: of_a_suite_run,
            OwnCheck: of_an_own_check,
            CiRun: of_a_ci_run,
            CheckResult: of_a_check,
            BuildResult: of_a_build,
            GateRecord: of_a_gate,
            ReviewResult: of_a_review,
            FixResult: of_a_fix,
            Verdict: of_a_verdict,
            RetryResult: of_a_retry,
            Outcome: of_an_outcome}
