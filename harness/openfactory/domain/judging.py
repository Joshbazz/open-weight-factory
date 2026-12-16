"""Several judges on one change: how their verdicts become one.

    The rule (Josh, 2026-11-27): the change passes when most of the judges pass it. Not all of them.

"Most" is more than half, so two judges who disagree do not pass a change, and neither does a judge whose answer
could not be read. One judge is a panel of one: its verdict is the panel's.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Sequence

from .records import Finding, Verdict

ANSWERS = ("pass", "fix", "incomplete", "no_change")       # what a judge may answer; anything else is unreadable


def readable(verdict: Verdict) -> Verdict:
    """The verdict as given, or with no answer when the judge said something that is not one of the four."""
    return verdict if verdict.answer in ANSWERS else replace(verdict, answer=None)


def most_pass(verdicts: Sequence[Verdict]) -> bool:
    passes = sum(1 for verdict in verdicts if verdict.passed)
    return passes * 2 > len(verdicts)


def panel_verdict(verdicts: Sequence[Verdict]) -> Verdict:
    """One verdict from the panel's.

    It is the first verdict on the side that carried the vote, with that side's findings put together file by file, every
    judge's cost and time added up, and each judge's own answer kept in `measures["panel"]`. What the losing side
    found is in that list and nowhere else: a PASS does not carry the blockers of the judges it outvoted."""
    if not verdicts:
        raise ValueError("a panel needs at least one judge")
    if len(verdicts) == 1:
        return verdicts[0]

    passed = most_pass(verdicts)
    carried = [verdict for verdict in verdicts if verdict.passed == passed]
    seats = [seat_of(number, verdict) for number, verdict in enumerate(verdicts, 1)]
    measures = {**carried[0].measures,
                "panel": seats,
                "panel_rule": "most",
                "panel_passes": sum(seat["passed"] for seat in seats)}
    return replace(carried[0],
                   findings=findings_by_file(carried),
                   usd=round(sum(verdict.usd for verdict in verdicts), 4),
                   seconds=round(sum(verdict.seconds for verdict in verdicts), 1),
                   measures=measures)


def seat_of(number: int, verdict: Verdict) -> dict:
    """What one judge on the panel said, for the record."""
    return {"seat": number,
            "answer": verdict.answer,
            "passed": verdict.passed,
            "summary": verdict.summary,
            "findings": [[found.severity, found.where, found.detail] for found in verdict.findings],
            "usd": verdict.usd,
            "seconds": verdict.seconds,
            "grade_id": verdict.measures.get("grade_id")}


SEVERITIES = ("blocker", "should_fix", "note")      # gravest first; a word that is not one of these ranks last


def findings_by_file(verdicts: Sequence[Verdict]) -> tuple[Finding, ...]:
    """One finding per file, at the gravest severity any of these judges gave it there (Josh, 2026-11-27: "merge
    by file and keep by severity").

    Judges word the same defect differently, so their findings cannot be matched by text. For each file, the
    words kept are those of the one judge who graded it gravest (the earlier seat when two agree): one judge's
    findings in a file are different defects, and another judge's are taken to be the same ones again. What the
    others wrote stays in the panel's record."""
    files = []
    for verdict in verdicts:
        for found in verdict.findings:
            if file_of(found) not in files:
                files.append(file_of(found))

    merged = []
    for file in files:
        per_judge = [[found for found in verdict.findings if file_of(found) == file] for verdict in verdicts]
        gravest = min((found for found in per_judge if found), key=lambda found: min(rank(f) for f in found))
        merged.append(as_one(gravest))
    return tuple(merged)


def as_one(found: Sequence[Finding]) -> Finding:
    """One judge's findings in one file as one finding: the gravest severity, and every description."""
    if len(found) == 1:
        return found[0]
    in_order = sorted(found, key=rank)
    details = "\n\n".join(f"{one.where}: {one.detail}" for one in in_order)
    return Finding(in_order[0].severity, file_of(in_order[0]), details, in_order[0].raised_by)


def file_of(found: Finding) -> str:
    """"a/b.py:91 (the fixture)" -> "a/b.py": the file a finding is in, as far as its place names one."""
    return str(found.where).split(" ")[0].split(":")[0]


def rank(found: Finding) -> int:
    return SEVERITIES.index(found.severity) if found.severity in SEVERITIES else len(SEVERITIES)
