"""Use case: have the planner divide a ticket into parts, and refuse a plan whose parts are too big.

    Ticket  ->  Planner  ->  tidy, count, check the size rule  ->  (refused: one more try, told why)  ->  the plan

The planner writes a contract, not code: who owns which files, what each part must provide to the others, which
of the ticket's rules bind each part, and where each change goes. The holdout checks never reach it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..domain import planning
from ..domain.records import Ticket
from ..ports import Planner, Workspace


@dataclass(frozen=True)
class Planned:
    plan: dict                      # the plan as it will be saved
    check: dict                     # what was counted about it
    refused_first: Optional[dict]   # the first try's check, when it broke the size rule and was planned again

    @property
    def usable(self) -> bool:
        """It has parts, none too big, no file owned twice, and the planner did not end in an error."""
        has_parts = bool(self.plan.get("shards"))
        within_the_rules = not self.check["too_big"] and not self.check["file_overlap"]
        return has_parts and within_the_rules and not self.check.get("is_error")


def plan_ticket(ticket: Ticket, planner: Planner, workspace: Workspace) -> Planned:
    """One plan; or, when its parts break the size rule, one more try with the reason given."""
    if "HOLDOUT" in ticket.text.upper():
        raise ValueError("the ticket text carries holdout text: it must not reach the planner")
    plan, check = one_try(ticket, planner, workspace, note="", attempt=1)
    note = planning.refusal_note(check["too_big"])
    if note is None:
        return Planned(plan, check, None)
    again, check_again = one_try(ticket, planner, workspace, note, attempt=2)
    return Planned(again, check_again, refused_first=check)


def one_try(ticket: Ticket, planner: Planner, workspace: Workspace, note: str, attempt: int) -> tuple[dict, dict]:
    draft = planner.plan(ticket, note, attempt)
    plan, overlap = planning.tidy(draft.plan, ticket.repo, [r.repo for r in ticket.repos] if ticket.multi else ())
    lines_at_base = lambda path: line_count(workspace.read_at_base(ticket, path))
    return plan, planning.check(ticket.id, plan, overlap, draft.usage, lines_at_base)


def line_count(text: Optional[str]) -> int:
    """Lines of a file, 0 when it is not there (a new file)."""
    return 0 if text is None else text.count("\n") + (1 if text and not text.endswith("\n") else 0)
