"""Stages 4 and 5, review and fix: the open-weight model checks its own work before the verifier sees it.

    review   Change + Plan -> ReviewResult     the reviewers, all at once: one per plan part unless the round's
                                               settings share it out otherwise. They change nothing.
    fix      Change + findings -> FixResult    one session fixes what was kept; the change is made green again

What the verifier sends back costs a whole extra round, so a problem found here is cheap. A reviewer's finding
is believed only after its quotes are matched against the real file and the real ticket (domain/findings.py).
"""
from __future__ import annotations

from typing import Callable, Sequence

from ..domain import findings as F
from ..domain.notes import decisions_of, notes_view
from ..domain.prompts import Prompts
from ..domain.records import (Change, FixResult, Plan, ReviewFinding, ReviewResult, ReviewerShare, SessionLimits,
                              SessionRequest, SessionResult, Ticket)
from ..domain.reviewing import review_shares
from .build import bullets, report_status
from .job import Job
from .tracing import stage
from .check import make_green, plan_lines

SHARE_GOES_BEFORE = "## What counts as a problem"

REVIEW_LIMITS = SessionLimits(timeout_s=5 * 60)              # a reader: no edit deadline and no nudge to edit
FIX_LIMITS = SessionLimits(timeout_s=25 * 60, first_edit_s=12 * 60, read_budget=20, nudge_s=5 * 60,
                           stall_tokens=20_000)


@stage("review")
def review(job: Job, change: Change, limits: SessionLimits = REVIEW_LIMITS) -> ReviewResult:
    ticket, plan, prompts = job.ticket, job.plan, job.ports.prompts

    # The reviewers, as the round's settings share the review out: one per plan part unless told otherwise.
    # All are started together, and each is shown the whole change.
    shares = review_shares(plan, job.settings.review_split, job.settings.reviewers_each)
    session_of = {share.id: job.session(f"subverify-{share.id}") for share in shares}
    requests = [SessionRequest(session_of[share.id], "review",
                               reviewer_prompt(ticket, plan, share, len(shares), limits, prompts),
                               limits, start_diff=change.diff)
                for share in shares]
    sessions = job.ports.builder.run(requests)

    # Each reviewer's answer is read, and each finding checked against the file and the ticket.
    kept_by_share, per_share, dropped = {}, {}, []
    for share in shares:
        raw, parsed, partial = what_a_reviewer_said(sessions[session_of[share.id]])
        kept, refused = F.validate(raw, ticket.repo, change.files, job.ports.workspace.read, ticket.text)
        kept_by_share[share.id] = kept
        dropped += [dict(x, part=share.id) for x in refused]
        per_share[share.id] = {"raised": len(raw), "kept": len(kept), "parsed": parsed, "partial": partial}

    merged, duplicates = F.merge(kept_by_share)
    by_share = {share_id: sessions[session_id] for share_id, session_id in session_of.items()}
    return ReviewResult(kept=tuple(merged), duplicates=tuple(duplicates), dropped=tuple(dropped),
                        per_part=per_share, sessions=by_share)


def what_a_reviewer_said(session: SessionResult) -> tuple[list, bool, bool]:
    """-> (its findings as it wrote them, whether an answer could be read at all, whether that answer is partial).

    A reviewer that ran out of time has no closing report; what it saved to its file as it went is taken then."""
    said, partial = F.last_json(session.report, "findings"), False
    if said is None and session.review_file:
        said, partial = F.last_json(session.review_file, "findings"), True
    findings = said.get("findings") if said else None
    return (findings if isinstance(findings, list) else []), said is not None, partial


@stage("fix")
def fix(job: Job, change: Change, findings: Sequence[ReviewFinding], repair: str = "repair",
        misfits_of: Callable[[Change], Sequence[str]] = lambda change: ()) -> FixResult:
    """One session gets every kept finding. It must write a failing test first, and may answer `not_reproduced`.
    A fix that changes the code is made green like a build; one that still leaves the suite red is thrown away.

    `repair` names the repair session that making it green may need. `misfits_of` reads the fixed code for names
    the parts use on each other that are not there."""
    if not findings:
        return FixResult(change)
    ticket, prompts, notes, workspace = job.ticket, job.ports.prompts, job.ports.notes, job.ports.workspace

    instructions = (prompts.plan_note.format(plan=plan_lines(job.plan))
                    + prompts.fix.format(findings=F.listing(list(findings)))
                    + "\n" + notes_view(notes.entries(), "reviewfix"))
    request = SessionRequest(job.session("partfix"), "fix", instructions + prompts.decisions, FIX_LIMITS,
                             start_diff=change.diff)
    session = job.ports.builder.run([request])[request.id]
    outcomes = what_the_fix_said_of_each(session)
    sent = len(findings)

    fixed = workspace.replace(ticket, session.diff, change.revision) if session.diff.strip() else change
    notes.add("partfix", "decisions", part="", status=report_status(session.report),
              items=decisions_of(session.report))
    if fixed.diff == change.diff:
        return FixResult(change, sent=sent, session=session, outcomes=outcomes)

    gate = make_green(job, fixed, repair, misfits_of(fixed))
    if not gate.result.green:
        # Still red after its one repair: the fix is thrown away and the change is put back as it was.
        back = workspace.replace(ticket, change.diff, change.revision)
        return FixResult(back, sent=sent, session=session, outcomes=outcomes, changed=True, gate=gate,
                         reverted=True)
    return FixResult(gate.change, sent=sent, session=session, outcomes=outcomes, changed=True, gate=gate)


def what_the_fix_said_of_each(session: SessionResult) -> dict[int, object]:
    """finding number -> "fixed" | "not_reproduced" | ..., from the `results` list in the session's report."""
    answered = (F.last_json(session.report, "results") or {}).get("results") or []
    numbered = [x for x in answered if isinstance(x, dict) and str(x.get("n", "")).isdigit()]
    return {int(x["n"]): x.get("outcome") for x in numbered}


def reviewer_prompt(ticket: Ticket, plan: Plan, share: ReviewerShare, reviewers: int, limits: SessionLimits,
                    prompts: Prompts) -> str:
    """The reviewer's prompt with its share put in before the section on what counts as a problem.
    `{root}` is left in for the packet writer: only it knows where the session's folder is on the pod."""
    prompt = prompts.reviewer.format(root="{root}", repo=ticket.repo, suite=ticket.suite, n=len(plan.parts),
                                     max=F.MAX_PER_REVIEWER, spec="", contract_field="")
    its_share = prompts.reviewer_share.format(
        n=reviewers, title=share.title, files=", ".join(share.files), repo=ticket.repo, suite=ticket.suite,
        ids="the acceptance criteria this part covers:\n" + bullets(share.acceptance),
        mins=round(limits.timeout_s / 60))
    return prompt.replace(SHARE_GOES_BEFORE, its_share.lstrip("\n") + SHARE_GOES_BEFORE, 1)
