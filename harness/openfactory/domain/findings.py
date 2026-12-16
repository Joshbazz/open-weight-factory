"""Reviewers' findings: reading them out of a report, throwing out the invented ones, and folding duplicates.

Pure functions. A reviewer is a model and can make a problem up, so nothing it reports is believed until the
mechanical check in `validate` has matched its quotes against the real file and the real ticket.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional

from .records import ReviewFinding

MAX_PER_REVIEWER = 5
EXTRA_READ = 5                  # findings past the limit that are still read, so each is told it was over
MIN_CODE_QUOTE, MIN_TICKET_QUOTE, MIN_SCENARIO = 8, 12, 20      # characters, once spacing is flattened


def last_json(text: str, key: str) -> Optional[dict]:
    """The last JSON object in `text` that has `key`, or None. Fenced blocks first, then any balanced object."""
    text = text or ""
    candidates = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    for opening in re.finditer(r"\{", text):
        depth = 0
        for j in range(opening.start(), len(text)):
            depth += text[j] == "{"
            depth -= text[j] == "}"
            if depth == 0:
                candidates.append(text[opening.start():j + 1])
                break
    for candidate in reversed(candidates):
        try:
            found = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(found, dict) and key in found:
            return found
    return None


def squash(text: str) -> str:
    """Text with spacing and markdown marks flattened, so a quote matches its source however it was wrapped."""
    return re.sub(r"[\s`*_]+", " ", text or "").strip().lower()


def validate(raw: list, repo: str, changed: tuple[str, ...], read_file: Callable[[str], Optional[str]],
             ticket_text: str) -> tuple[list[ReviewFinding], list[dict]]:
    """A finding is kept only if its file is part of the change, its code quote is really in that file as it
    stands, its ticket quote is really in the ticket, and it gives a concrete case.
    -> (kept, dropped with the reason). Only the first ten are read, and at most five are kept."""
    ticket = squash(ticket_text)
    kept, dropped = [], []
    for number, finding in enumerate((raw or [])[:MAX_PER_REVIEWER + EXTRA_READ], 1):
        path = str(finding.get("file", "")).split(f"{repo}/")[-1].lstrip("/")
        source = read_file(path) if path in changed else None
        why = why_not_believed(finding, number, path in changed, source, ticket)
        if why:
            problem = str(finding.get("problem", ""))[:200]
            dropped.append({"n": number, "file": path, "problem": problem, "why": why})
            continue
        kept.append(ReviewFinding(
            n=len(kept) + 1, severity=finding["severity"], file=path, line=finding.get("line"),
            code=finding.get("code"), ticket=finding.get("ticket"), problem=finding.get("problem"),
            scenario=finding.get("scenario"), after_the_fix=finding.get("after_the_fix"),
            contract=finding.get("contract")))
    return kept, dropped


def why_not_believed(finding: dict, number: int, in_the_change: bool, source: Optional[str],
                     ticket: str) -> Optional[str]:
    """The first reason a finding is dropped, or None when it is kept. `ticket` is the ticket's text, squashed."""
    code = squash(str(finding.get("code", "")))
    quote = squash(str(finding.get("ticket", "")))
    scenario = squash(str(finding.get("scenario", "")))
    if number > MAX_PER_REVIEWER:
        return f"over the limit of {MAX_PER_REVIEWER}"
    if finding.get("severity") not in ("blocker", "should_fix"):
        return "no severity of blocker or should_fix"
    if not in_the_change:
        return "the file is not part of the change"
    if source is None:
        return "the file does not exist"
    if len(code) < MIN_CODE_QUOTE or code not in squash(source):
        return "the code quote is not a line of the file as it stands"
    if len(quote) < MIN_TICKET_QUOTE or quote not in ticket:
        return "the ticket quote is not in the ticket"
    if len(scenario) < MIN_SCENARIO:
        return "no concrete scenario"
    return None


def merge(kept_by_part: dict[str, list[ReviewFinding]]) -> tuple[list[ReviewFinding], list[dict]]:
    """Every reviewer's kept findings as one numbered list. Two findings from different reviewers are one defect
    when they name the same file and the same contract item; the second is folded into the first under `also`,
    so the fix session still sees every place it was seen. Two findings from one reviewer are never folded."""
    merged, duplicates, first_seen = [], [], {}
    for part, kept in kept_by_part.items():
        for f in kept:
            key = (f.file, str(f.contract or "").strip().upper())
            first = first_seen.get(key)
            if first is not None and merged[first].part != part:
                one = merged[first]
                seen_again = {"line": f.line, "code": f.code, "problem": f.problem, "scenario": f.scenario,
                              "lens": part}
                merged[first] = one.with_also(seen_again)
                duplicates.append({"lens": part, "same_as": f"{one.part}#{one.part_n}", "file": f.file,
                                   "contract": f.contract, "lines": [one.line, f.line]})
                continue
            first_seen.setdefault(key, len(merged))
            merged.append(f.numbered(len(merged) + 1, part))
    return merged, duplicates


def listing(findings: list[ReviewFinding]) -> str:
    """The findings as a fix session reads them."""
    return "\n\n".join(one_listed(finding) for finding in findings)


def one_listed(f: ReviewFinding) -> str:
    text = (f"Problem {f.n} [{f.severity}] {f.file}, line {f.line}\n  the line: {str(f.code).strip()}\n"
            f"  the ticket says: {str(f.ticket).strip()}\n  contract item: {f.contract}\n"
            f"  what is said to be wrong: {f.problem}\n  the case: {f.scenario}\n"
            f"  after the fix: {f.after_the_fix}")
    for again in f.also:
        text += (f"\n  also seen at line {again.get('line')}: {str(again.get('code')).strip()}"
                 f"\n    {again.get('problem')}")
    return text
