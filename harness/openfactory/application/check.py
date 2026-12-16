"""Stages 2 and 3, check and repair, and the step that joins them: make_green.

    check        Change -> CheckResult             the suite, the ticket's own check, then CI. It changes nothing.
    repair       Change + CheckResult -> Change    one builder session, told exactly what fails
    make_green   check; if red: repair, then check again. One repair, never two.

Read `make_green` first, then `check`. The rest of the file is what a repair session is told.
"""
from __future__ import annotations

from typing import Sequence

from ..domain.notes import decisions_of, notes_view
from ..domain.prompts import Prompts
from ..domain.records import Change, CheckResult, GateRecord, Plan, SessionLimits, SessionRequest, Ticket
from ..ports import Checker
from .build import report_status
from .job import Job
from .tracing import stage

REPAIR_LIMITS = SessionLimits(timeout_s=15 * 60, first_edit_s=6 * 60, read_budget=20, nudge_s=4 * 60,
                              stall_tokens=20_000)
MAX_LISTED = 40                 # failures named in a repair prompt; the rest are counted
MAX_MISFITS = 8                 # a longer list of misfits says the fit check is wrong, not the change (S26)
MAX_MISFITS_SHOWN = 20


@stage("make_green")
def make_green(job: Job, change: Change, repair: str = "repair", misfits: Sequence[str] = ()) -> GateRecord:
    """`repair` names the repair session, should one be needed. `misfits` are names the parts use on each other
    that the joined code does not have: they go to the repair session with the failures. Alone they start no
    repair."""
    gate = check_only(job, change, misfits)
    if gate.before.green:
        return gate

    ports = job.ports
    change, red = gate.change, gate.before
    told = repair_instructions(job.ticket, job.plan, red, misfits, ports.notes.entries(), ports.prompts)
    request = SessionRequest(job.session(repair), "repair", told + ports.prompts.decisions, REPAIR_LIMITS,
                             start_diff=change.diff)
    session = ports.builder.run([request])[request.id]

    # A session that changed nothing leaves the change as it was.
    if session.diff.strip():
        change = ports.workspace.replace(job.ticket, session.diff, change.revision)
    ports.notes.add("repair", "decisions", part="", status=report_status(session.report),
                    items=decisions_of(session.report))

    after = check(job.ticket, change, ports.checker, job.settings.ci_at_gate, repaired=True)
    return GateRecord(change, red, after, session, gate.tidying, tuple(misfits))


@stage("check_only")
def check_only(job: Job, change: Change, misfits: Sequence[str] = ()) -> GateRecord:
    """Stray files out, then one check, and no repair whatever it finds. A retry is checked this way."""
    change, tidying = job.ports.workspace.tidy(job.ticket, change, job.planned_files)
    result = check(job.ticket, change, job.ports.checker, job.settings.ci_at_gate)
    return GateRecord(change, result, tidying=tidying, misfits=tuple(misfits))


def check(ticket: Ticket, change: Change, checker: Checker, with_ci: bool = True,
          repaired: bool = False) -> CheckResult:
    """The suite, then the ticket's own check, then CI.

    CI takes minutes, so it runs only on a change the suite and the ticket's own check already pass. It is here
    at all because the suite runs on a newer Python than CI does: S31's change passed the suite and the verifier,
    and failed one test on CI's Python 3.9."""
    suite = checker.suite(ticket, change)

    own = checker.own_check(ticket, change)
    if own:
        # A test the suite already named is not named twice.
        only_here = tuple(x for x in own.failures if x not in suite.new_failures)
        own = type(own)(own.expression, only_here)

    suite_is_green = not suite.crashed and not suite.new_failures
    own_is_green = not (own and own.failures)
    ci = checker.ci(ticket, change) if with_ci and suite_is_green and own_is_green else None
    ci_failures = ci.new_failures if ci else ()

    return CheckResult(tests_run=suite.tests_run,
                       new_failures=suite.new_failures + ci_failures,
                       crashed=suite.crashed,
                       seconds=suite.seconds,
                       repaired=repaired,
                       own_check=own,
                       junit=suite.junit,
                       reports=suite.reports,
                       ci_failures=ci_failures,
                       ci_log=ci.log if ci else "")


# ------------------------------------------------------------------------------------- what a repair is told


def repair_instructions(ticket: Ticket, plan: Plan, red: CheckResult, misfits: Sequence[str], notes: list[dict],
                        prompts: Prompts) -> str:
    """The plan in brief, then exactly what fails, then the build notes."""
    the_plan = prompts.plan_note.format(plan=plan_lines(plan))
    what_fails = prompts.repair.format(who="It was built in parts that were then put together. ",
                                       failures=failure_text(ticket, red, misfits, prompts))
    return the_plan + what_fails + "\n" + notes_view(notes, "repair")


def failure_text(ticket: Ticket, red: CheckResult, misfits: Sequence[str], prompts: Prompts) -> str:
    """Up to forty failing tests by name; then the ticket's own check, the misfits and CI's log, where there
    are any."""
    own = red.own_check.failures if red.own_check else ()

    text = "\n".join(f"  {x}" for x in red.new_failures[:MAX_LISTED])
    if not text and not own:
        text = "  (the suite did not finish: see the log)"
    if len(red.new_failures) > MAX_LISTED:
        text += f"\n  and {len(red.new_failures) - MAX_LISTED} more"

    if own:
        command = f'run-tests {ticket.repo} {ticket.suite} -- tests -k "{red.own_check.expression}"'
        text += (f"\n\nThese pass in the whole suite but fail when the ticket's own check is run by itself "
                 f"(`{command}`), so one test is leaving something "
                 f"changed for the tests after it (a function replaced on a module and not put back, "
                 f"for example):\n"
                 + "\n".join(f"  {x}" for x in own[:MAX_LISTED]))

    if misfits and len(misfits) <= MAX_MISFITS:
        text += ("\n\nA check of the names the parts use on each other, against the joined code, also found:\n"
                 + "\n".join(f"  {x}" for x in misfits[:MAX_MISFITS_SHOWN]))

    if red.ci_log:
        text += prompts.ci_note.format(log=red.ci_log)
    return text


def plan_lines(plan: Plan) -> str:
    """One line per part: its scope, its files, what it provides and the rules that bind it."""
    lines = []
    for part in plan.parts:
        line = f"- Part {part.id} ({part.title}): {part.scope} Files: {', '.join(part.write_files)}."
        if part.provides:
            line += f" Provides: {'; '.join(part.provides)}."
        if part.constraints:
            line += f" Rules: {'; '.join(part.constraints)}."
        lines.append(line)
    if plan.integration:
        lines.append(f"- Together: {plan.integration}")
    return "\n".join(lines)
