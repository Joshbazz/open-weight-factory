"""Why a change was not passed, read off its verdict and its outcome with no model asked: a goodput says how many
rounds missed, and this says what to look at.

The categories are the things the factory's own records can show to be wrong, in the order they are checked:

    no verdict            nothing was judged
    suite red             the suite had new failures on the last revision
    hard gate             one of the factory's hard gates refused the change
    holdout failed        the judge found a holdout check failing
    criteria not met      the judge marked an acceptance criterion not met
    criteria unproven     the judge could not show a criterion either way
    blocker finding       the judge raised a finding that blocks the merge
    should-fix finding    the judge did not pass it and raised a finding it says should be fixed
    incomplete            the judge's answer was "incomplete": the change is not all there
    CI red                the verdict was pass and CI was not green
    retry did not fix     a retry was spent and the last verdict still was not pass

A round can be in several at once. Beside the categories are the counts they were read from, so a category can be
looked into without opening the run.
"""
from __future__ import annotations

from typing import Optional

COUNTS = ("criteria_met", "criteria_not_met", "criteria_unproven", "findings_blocker", "findings_should_fix",
          "findings_note", "holdouts_failed")


def why_not_passed(scores: list[dict], ready: Optional[dict]) -> dict:
    """-> fail_reasons (the categories, comma-separated, None when the last verdict passed and CI did not object),
    the counts they were read from, the files the blocking findings are in, and CI's failed jobs."""
    told = {"fail_reasons": None, "finding_files": None, "ci_failed_jobs": None, **dict.fromkeys(COUNTS)}
    if not scores:
        told["fail_reasons"] = "no verdict" if ready is not None else None
        return told
    last = scores[-1]
    told.update(counted(last))
    jobs = ((ready or {}).get("ci") or {}).get("jobs") or {}
    failed_jobs = sorted(job for job, said in jobs.items() if said == "failure")
    ci_red = ready is not None and (ready.get("ci") or {}).get("green") is False
    checks = (("suite red", last.get("suite_ok") is False),
              ("hard gate", bool(last.get("gates_hard"))),
              ("holdout failed", bool(told["holdouts_failed"])),
              ("criteria not met", bool(told["criteria_not_met"])),
              ("criteria unproven", bool(told["criteria_unproven"])),
              ("blocker finding", bool(told["findings_blocker"])),
              ("should-fix finding", bool(told["findings_should_fix"]) and last.get("verdict") != "pass"),
              ("incomplete", last.get("verdict") == "incomplete"),
              ("CI red", ci_red and last.get("verdict") == "pass"),
              ("retry did not fix", len(scores) > 1 and last.get("verdict") != "pass"))
    reasons = [name for name, is_so in checks if is_so]
    passed = last.get("verdict") == "pass" and not ci_red
    told.update(fail_reasons=", ".join(reasons) or (None if passed else "not passed, no cause recorded"),
                ci_failed_jobs=", ".join(failed_jobs) or None)
    return told


def counted(score: dict) -> dict:
    """What one verdict's record says, as counts."""
    statuses = [criterion[0] if isinstance(criterion, (list, tuple)) else criterion.get("status")
                for criterion in score.get("criteria") or []]
    findings = (score.get("verifier_raw") or {}).get("findings") or []
    of = lambda severity: sum(found.get("severity") == severity for found in findings)
    blocking = [found for found in findings if found.get("severity") in ("blocker", "should_fix")]
    # "a/b.py:91 (the fixture)" -> "a/b.py": the file a finding is in, as far as its place names one
    files = sorted({str(found["where"]).split(" ")[0].split(":")[0] for found in blocking if found.get("where")})
    return {"criteria_met": statuses.count("met"),
            "criteria_not_met": statuses.count("not_met"),
            "criteria_unproven": statuses.count("unproven"),
            "findings_blocker": of("blocker"),
            "findings_should_fix": of("should_fix"),
            "findings_note": of("note"),
            "holdouts_failed": (score.get("holdouts") or {}).get("failed"),
            "finding_files": ", ".join(files) or None}


# ------------------------------------------------------------------------------- the judge's findings, one by one

def judge_findings(ticket: str, run: str, kind: str, scores: list[dict]) -> list[dict]:
    """Every finding the judge wrote for a run, one row each: the raw material of a pitfalls file (12-01: what the
    judge keeps sending back is told to the next builder, as the production factory's recurring_findings.md is).

    A verdict that failed a holdout check is marked `from_holdout`: its findings may describe a hidden check's
    defect, and a builder must never be told one, so a pitfalls file is written from the rest only."""
    rows = []
    for revision, score in enumerate(scores, 1):
        from_holdout = bool((score.get("holdouts") or {}).get("failed"))
        for found in (score.get("verifier_raw") or {}).get("findings") or []:
            rows.append({"ticket": ticket, "run": run, "kind": kind, "revision": revision,
                         "verdict": score.get("verdict"), "severity": found.get("severity"),
                         "where": found.get("where"), "detail": found.get("detail"),
                         "from_holdout": from_holdout})
    return rows
