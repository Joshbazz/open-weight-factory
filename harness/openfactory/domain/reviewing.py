"""How the review is shared out: who reads what before the judge does.

A reviewer is the builder model reading the joined change for problems. How many there are, and what each is
asked to look at, is a setting of the round:

    split "per-part" (the default)   one share per part of the plan: that part's files and criteria
    split "whole"                    one share: every file and every criterion
    each  N                          N reviewers on every share, working apart; what two of them both find is
                                     folded into one finding (domain/findings.py)

So the number of reviewers is shares x each: one, one per part, two per part, five on the whole change.
Review switched off altogether is the round's `review` setting.
"""
from __future__ import annotations

from .records import Plan, ReviewerShare

SPLITS = ("per-part", "whole")


def review_shares(plan: Plan, split: str = "per-part", each: int = 1) -> tuple[ReviewerShare, ...]:
    """One share per reviewer. A share's id names its session and its findings: "a", "a-2", "all", "all-2"."""
    if split not in SPLITS:
        raise ValueError(f"the review is split {' or '.join(SPLITS)}; got {split!r}")
    if each < 1:
        raise ValueError(f"at least one reviewer on each share; got {each} (to switch the review off, set review off)")

    if split == "per-part":
        areas = [(part.id, part.title, part.write_files, part.acceptance) for part in plan.parts]
    else:
        files = tuple(file for part in plan.parts for file in part.write_files)
        criteria = tuple(item for part in plan.parts for item in part.acceptance)
        areas = [("all", "the whole change", files, criteria)]

    shares = []
    for area_id, title, files, criteria in areas:
        for number in range(1, each + 1):
            share_id = area_id if number == 1 else f"{area_id}-{number}"
            shares.append(ReviewerShare(share_id, title, tuple(files), tuple(criteria)))
    return tuple(shares)
