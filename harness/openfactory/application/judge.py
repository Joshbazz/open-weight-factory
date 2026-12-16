"""Stage 6, judge: one verdict on one version of the change.

    Change + the check that stands + the builder's report  ->  Judge  ->  Verdict

The stage does not know who the judge is. Today it is the factory's own Opus verifier (adapters/judge_claude.py);
anything that takes a JudgeCase and returns a Verdict can stand in its place, and so can several of them at once
(adapters/judge_panel.py: the change passes when most pass).
"""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

from ..domain.judging import readable
from ..domain.records import Change, CheckResult, JudgeCase, ReviewResult, Verdict
from .job import Job
from .tracing import stage


@stage("judge")
def judge(job: Job, change: Change, check: CheckResult, report: str,
          review: Optional[ReviewResult] = None) -> Verdict:
    still_red = red_after_repair(check)
    if still_red:
        # A change the tests already call red is not worth a verdict. S20 paid $1.13 for one that only cited
        # the failing test the gate had already named.
        return Verdict("incomplete", suite_ok=False, gates_ok=False, incomplete=still_red)

    # Whoever the judge is, an answer that is not one of the four is no answer.
    verdict = readable(job.ports.judge.judge(JudgeCase(job.ticket, change, check, report)))
    if review is not None:
        measures = {**verdict.measures, "sub_verify_catch": caught_first(verdict, review)}
        verdict = replace(verdict, measures=measures)
    return verdict


def red_after_repair(check: CheckResult) -> tuple[str, ...]:
    """What still fails after the repair session. Empty for a check that is green, and for one no repair was
    tried on: only a change still red after its repair is kept from the judge."""
    if not check.repaired or check.green:
        return ()
    own = check.own_check.failures if check.own_check else ()
    failing = tuple(sorted(set(check.new_failures) | set(own)))
    return failing + (("(the suite did not finish)",) if check.crashed else ())


def caught_first(verdict: Verdict, review: ReviewResult) -> dict:
    """Do the cheap reviewers earn their tokens? The files the judge found a blocking problem in, set beside the
    files the reviewers had already raised. Compared by file name: it is the only key both sides have.
    (The key names are the ones score.json has always used: "opus" is the judge, "sub" the reviewers.)"""
    file_name = lambda where: str(where).split(":")[0].split(" ")[0].split("/")[-1]
    blocking = [f for f in verdict.findings if f.severity in ("blocker", "should_fix")]

    reviewers = sorted({str(f.file).split("/")[-1] for f in review.kept} - {""})
    judged = sorted({file_name(f.where) for f in blocking} - {""})
    return {"by": "file", "opus_items": judged, "sub_items": reviewers,
            "raised_first": sorted(set(judged) & set(reviewers))}
