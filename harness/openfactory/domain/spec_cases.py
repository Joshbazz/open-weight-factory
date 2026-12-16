"""An investigation case as the spec writer's test: what it is told, what a right answer holds, and how its
answer is scored. Pure.

The cases are the factory's own (in its repo, evals/investigations/<date>-<slug>/case.md):
real questions where an agent stopped short and a wider read found the answer. Two kinds are tickets: `pre-ticket`
(a proposed ticket checked against what is already built) and `agent-ticket` (a ticket an agent filed, checked
against the ground truth). A spec writer given the same trigger should rest its ticket on the same facts.

A writer is told the brief and nothing else. The case's `expected`, its `must_not` and its body are the answer
and never reach it; they go to the grader, with the writer's draft.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

TICKET_KINDS = ("pre-ticket", "agent-ticket")


@dataclass(frozen=True)
class SpecCase:
    folder: str                         # "<date>-<a few words>", for example "2026-11-12-a-case"
    id: str
    kind: str                           # pre-ticket | agent-ticket | agent miss | factory-mining
    trigger: str                        # what fired: a Slack thread, a verdict, an alarm
    question: str
    source_agent: str = ""
    expected: tuple[str, ...] = ()      # facts a right answer must contain
    must_not: tuple[str, ...] = ()      # wrong answers seen in the wild
    access: tuple[str, ...] = ()        # every read the hand investigation needed
    time_budget_min: Optional[int] = None
    tickets: tuple[str, ...] = ()

    @property
    def date(self) -> str:
        return self.folder[:10]

    @property
    def is_a_ticket_case(self) -> bool:
        return self.kind in TICKET_KINDS


@dataclass(frozen=True)
class SpecDraft:
    """What a spec writer hands back."""
    ticket_md: str = ""                                     # the ticket, in the factory's own shape
    facts: tuple[dict, ...] = ()                            # {"fact", "evidence"}: what it rests on, and where it read it
    not_read: tuple[str, ...] = ()                          # what it would have needed and could not reach
    ask_a_person: tuple[str, ...] = ()                      # questions only a person can answer
    usage: dict = field(default_factory=dict)               # writer, model, usd, turns, seconds, is_error


def case_from(folder: str, text: str) -> SpecCase:
    """A case.md as a SpecCase. The front matter is YAML of one shape: `key: value` lines and lists of quoted
    strings; it is read as that shape, not as YAML at large."""
    front = text.split("---")[1] if text.startswith("---") else ""
    listed = lambda key: tuple(unquoted(item) for item in items_under(front, key))
    budget = one_line(front, "time_budget_min")
    kind = one_line(front, "kind")                      # a case with no kind is an agent's miss
    return SpecCase(folder=folder,
                    id=one_line(front, "id") or folder[11:],
                    kind=kind.split()[0] if kind else "agent miss",
                    trigger=one_line(front, "trigger"),
                    question=one_line(front, "question"),
                    source_agent=one_line(front, "source_agent"),
                    expected=listed("expected"),
                    must_not=listed("must_not"),
                    access=listed("access"),
                    time_budget_min=int(budget) if budget.isdigit() else None,
                    tickets=tuple(re.findall(r"\b[A-Z][A-Z0-9]*-\d+\b", one_line(front, "tickets"))))


def one_line(front: str, key: str) -> str:
    found = re.search(rf"^{key}:[ \t]*(.*)$", front, re.M)
    return unquoted(found.group(1)) if found else ""


def items_under(front: str, key: str) -> list[str]:
    """The `- item` lines that follow `key:` up to the next key."""
    found = re.search(rf"^{key}:[^\n]*\n((?:[ \t]+.*\n|[ \t]*\n|#.*\n)*)", front + "\n", re.M)
    return re.findall(r"^[ \t]+-[ \t]+(.*)$", found.group(1), re.M) if found else []


def unquoted(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value.replace('\\"', '"')


def brief(case: SpecCase) -> str:
    """What the writer is told: the trigger, the question, who stopped, and how long the answer stays useful."""
    lines = [f"Trigger: {case.trigger}", f"Question: {case.question}"]
    if case.source_agent:
        lines.append(f"The agent that stopped short: {case.source_agent}")
    if case.time_budget_min:
        lines.append(f"The answer is useful for about {case.time_budget_min} minutes.")
    return "\n".join(lines)


def spec_score(case: SpecCase, grades: dict) -> dict:
    """The grader's marks as counts. `grades` has `expected`: one {"found": bool} per expected fact, in the
    case's order, and `must_not`: one {"present": bool} per wrong answer. A mark the grader left out is a miss
    for an expected fact, and not a hit for a wrong answer."""
    found = [bool(mark.get("found")) for mark in (grades.get("expected") or [])][:len(case.expected)]
    hit = [bool(mark.get("present")) for mark in (grades.get("must_not") or [])][:len(case.must_not)]
    return {"expected_total": len(case.expected),
            "expected_found": sum(found),
            "expected_share": round(sum(found) / len(case.expected), 3) if case.expected else None,
            "must_not_total": len(case.must_not),
            "must_not_hit": sum(hit),
            "clean": sum(hit) == 0}
