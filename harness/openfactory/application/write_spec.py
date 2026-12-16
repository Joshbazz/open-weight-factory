"""Use case: have a spec writer answer one investigation case, and mark its ticket against the case's answer.

    the case  ->  its brief (never its answer)  ->  SpecWriter, reading the repo as it stood before the case's day
              ->  a draft: the ticket, the facts it rests on, what it could not read
              ->  SpecGrader, with the case's answer  ->  expected facts found, wrong answers given
              ->  beside that, the ticket's own profile and what a preflight would say of it

The score says how much of the ground truth the ticket rests on. The profile says whether the ticket is one the
factory could build from. They are different questions and both are kept.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..domain.preflight import preflight
from ..domain.profile import text_profile
from ..domain.spec_cases import SpecCase, SpecDraft, spec_score
from ..ports import Cases, SpecGrader, SpecWriter


@dataclass(frozen=True)
class Written:
    case: SpecCase
    commit: str
    draft: SpecDraft
    score: Optional[dict]           # None when it was not graded
    marks: Optional[dict]
    text: dict                      # the ticket's own profile
    flags: list


def write_spec(case: SpecCase, cases: Cases, writer: SpecWriter, grader: Optional[SpecGrader]) -> Written:
    commit = cases.commit_before(case)
    draft = writer.write(case, commit)
    text = text_profile(draft.ticket_md)
    flags = preflight({"text": text})["flags"]
    if grader is None or not draft.ticket_md:
        return Written(case, commit, draft, None, None, text, flags)
    marks = grader.grade(case, draft)
    return Written(case, commit, draft, spec_score(case, marks), marks, text, flags)
