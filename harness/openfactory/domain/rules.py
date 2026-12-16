"""The rules that turn records into decisions. Pure functions: same input, same answer, nothing touched."""
from __future__ import annotations

from typing import Optional, Sequence

from .records import Attempt, CiResult, Outcome

FACTORY_RETRIES = 1             # the Claude-only factory allows one retry, so only two attempts can decide a round


def deciding_attempt(attempts: Sequence[Attempt]) -> Attempt:
    """The attempt whose verdict counts: the last judged one within the factory's one-retry rule.

    A lab round may retry more than once. Those later attempts are kept on record but never decide the outcome,
    so a lab PASS always means what a factory PASS means."""
    judged = [a for a in attempts if a.verdict is not None and a.change.revision <= 1 + FACTORY_RETRIES]
    if not judged:
        raise ValueError("no attempt has a verdict yet")
    return max(judged, key=lambda a: a.change.revision)


def decide(attempts: Sequence[Attempt], ci: Optional[CiResult], ci_required: bool) -> Outcome:
    """PASS when the deciding attempt passed and CI is green. With CI required, no CI result is a FAIL."""
    a = deciding_attempt(attempts)
    ci_green = ci.green if ci is not None else not ci_required
    return Outcome(passed=a.verdict.passed and ci_green, decided_by=a.change.revision, verdict=a.verdict, ci=ci)
