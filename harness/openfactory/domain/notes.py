"""The build notes: what one session leaves for the sessions after it. Pure: entries in, text out.

An entry is a dict with a `role` (who it is about), a `kind`, and that kind's own fields:

    interface   part, provides           what a part promised the others (from the plan)
    decisions   part, status, items      the DECISIONS lines of a session's report
    finding     key, state, file, ...    a reviewer's or verifier's finding and where it stands
    protect     criteria, tests          what the last check found right, for a retry to keep working
"""
from __future__ import annotations

import re

VIEW_MAX_CHARS = 6000


def decisions_of(report: str) -> list[str]:
    """The `- ` lines under the last `DECISIONS:` line of a report, at most five, each cut to 300 characters."""
    lines = (report or "").splitlines()
    at = [i for i, line in enumerate(lines) if re.match(r"^\W*DECISIONS\W*:", line)]
    if not at:
        return []
    head = re.sub(r"^\W*DECISIONS\W*:\s*", "", lines[at[-1]]).strip()
    if head.lower().startswith("none"):
        return []
    found = [head[:300]] if head else []
    for line in lines[at[-1] + 1:]:
        if re.match(r"^\s*[-*]\s+", line):
            found.append(re.sub(r"^\s*[-*]\s+", "", line).strip()[:300])
        elif line.strip() and found:
            break
    return found[:5]


def notes_view(entries: list[dict], role: str) -> str:
    """The short view one role is given. A reviewer gets promises and decisions only, never findings.
    A repair or a retry also gets every finding with its state. A retry also gets what to keep working."""
    if role == "verifier":
        raise ValueError("the verifier is blind: it gets no build notes")
    lines = ["# Build notes", "",
             "Written by the lab from what each session reported. They say what was decided, not "
             "whether it is right: the ticket and the code decide that."]

    promises = [e for e in entries if e["kind"] == "interface"]
    if promises:
        lines += ["", "## What each part promised the others (from the plan)"]
        lines += [f"- part {e['part']}: {promise}" for e in promises for promise in e["provides"]]

    decisions = [e for e in entries if e["kind"] == "decisions" and e.get("items")]
    if decisions:
        lines += ["", "## Decisions the builders reported"]
        for e in decisions:
            who = e["role"] + (" " + e["part"] if e.get("part") else "")
            lines += [f"- {who}: {item}" for item in e["items"]]

    if role in ("retry", "repair"):
        lines += findings_and_where_each_stands(entries)
    if role == "retry":
        lines += what_to_keep_working(entries)

    text = "\n".join(lines) + "\n"
    if len(text) <= VIEW_MAX_CHARS:
        return text
    return text[:VIEW_MAX_CHARS - 60] + "\n(cut at the view's size limit)\n"


def findings_and_where_each_stands(entries: list[dict]) -> list[str]:
    latest = {e["key"]: e for e in entries if e["kind"] == "finding"}       # the last entry for a key is its state
    if not latest:
        return []
    lines = ["", "## Findings so far and where each stands"]
    for e in latest.values():
        why = f" ({e['why']})" if e.get("why") else ""
        where = f"{e.get('file', '')}:{e.get('line', '')}"
        lines.append(f"- [{e['state']}] {e.get('contract') or ''} {where}: {str(e.get('problem', ''))[:200]}{why}")
    return lines


def what_to_keep_working(entries: list[dict]) -> list[str]:
    """From the last `protect` entry: the criteria the judge called met, and how many tests pass per test file."""
    protect = [e for e in entries if e["kind"] == "protect"]
    if not protect:
        return []
    last = protect[-1]
    passing_in: dict[str, int] = {}
    for test in last.get("tests", []):
        test_file = test.split("::")[0]
        passing_in[test_file] = passing_in.get(test_file, 0) + 1
    lines = ["", "## Keep these working", "The last check found these right. Your fix must not break them."]
    lines += [f"- criterion met: {criterion}" for criterion in last.get("criteria", [])]
    lines += [f"- {test_file}: its {n} passing tests" for test_file, n in sorted(passing_in.items())]
    return lines
