"""Goodput: of the rounds that ran, the share that did what a round is for, within what it is allowed to take.

The serving world's goodput is the share of requests that meet every service-level objective, set beside raw
throughput because a system can do more work while less of it is any good. Here the request is a ticket and the
work is a round. A round is good when it ended PASS and met every objective set:

    max_minutes     ticket to verdict, without pod setup
    max_judge_usd   the verdicts' imputed Claude cost (None: no limit)
    retries_count   whether a PASS that needed a retry is still good (the factory allows one)

A round that recorded no outcome is not in the count at all: it can be called neither good nor bad. The count of
rounds behind a goodput is always given with it; a share of a handful of rounds is a starting point, not a result.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Objectives:
    max_minutes: float = 60
    max_judge_usd: Optional[float] = None
    retries_count: bool = True

    def said(self) -> str:
        """In words, for a page or a table's caption."""
        parts = ["PASS", f"within {self.max_minutes:g} minutes ticket to verdict"]
        if self.max_judge_usd is not None:
            parts.append(f"with at most ${self.max_judge_usd:g} of judge cost")
        parts.append("a retry allowed" if self.retries_count else "on the first verdict")
        return ", ".join(parts)


def missed(row: dict, wanted: Objectives) -> Optional[list[str]]:
    """Why a round was not good: [] for a good one, None for one that is not counted (not a round, or no outcome
    recorded)."""
    if row.get("kind") != "round" or not row.get("result"):
        return None
    why = []
    if row["result"] != "PASS":
        why.append("did not pass")
    if row.get("round_s") is None:
        why.append("time not recorded")
    elif row["round_s"] > wanted.max_minutes * 60:
        why.append("over the time limit")
    if wanted.max_judge_usd is not None and (row.get("judge_usd") or 0) > wanted.max_judge_usd:
        why.append("over the cost limit")
    if not wanted.retries_count and (row.get("revisions") or 0) > 1:
        why.append("needed a retry")
    return why


def marked(row: dict, wanted: Objectives) -> dict:
    """The row with `good` (True, False, or None when it is not counted) and `missed_because`."""
    why = missed(row, wanted)
    return {**row, "good": None if why is None else not why, "missed_because": ", ".join(why or []) or None}


def goodput(rows: list[dict], wanted: Objectives) -> dict:
    """Over rows already marked. -> counted, good, the share, why the others missed, and beside it the raw
    throughput it is to be read against: rounds and good rounds per hour of pod time the rounds themselves took."""
    counted = [row for row in rows if row.get("good") is not None]
    good = [row for row in counted if row["good"]]
    reasons = {}
    for row in counted:
        for reason in (row["missed_because"] or "").split(", ") if row["missed_because"] else []:
            reasons[reason] = reasons.get(reason, 0) + 1
    why = {}
    for row in counted:
        for reason in (row.get("fail_reasons") or "").split(", ") if row["result"] != "PASS" else []:
            if reason:
                why[reason] = why.get(reason, 0) + 1
    compared = [row for row in counted if row.get("same_verdict") is not None]
    hours = sum(row["round_s"] or 0 for row in counted) / 3600
    priced = [row for row in counted if row.get("gpu_usd") is not None]
    dollars = sum(row["gpu_usd"] for row in priced)
    minutes = sorted(row["round_s"] / 60 for row in counted if row.get("round_s"))
    return {"objectives": wanted.said(),
            "rounds": len(counted),
            "good": len(good),
            "goodput": share(len(good), len(counted)),
            "passed": sum(row["result"] == "PASS" for row in counted),
            "missed": dict(sorted(reasons.items(), key=lambda item: -item[1])),
            "did_not_pass_because": dict(sorted(why.items(), key=lambda item: -item[1])),
            "compared_with_the_factory": len(compared),
            "same_verdict": sum(row["same_verdict"] for row in compared),
            "verdict_parity": share(sum(row["same_verdict"] for row in compared), len(compared)),
            "rounds_per_pod_hour": round(len(counted) / hours, 2) if hours else None,
            "good_rounds_per_pod_hour": round(len(good) / hours, 2) if hours else None,
            "priced_rounds": len(priced),
            "good_rounds_per_gpu_usd": round(sum(row["good"] for row in priced) / dollars, 3) if dollars else None,
            "minutes_p50": percentile(minutes, 50),
            "minutes_p95": percentile(minutes, 95)}


def goodput_by(rows: list[dict], column: str, wanted: Objectives) -> list[dict]:
    """Goodput for each value of one column (the ticket, the version, the judge), the most rounds first. A value
    with no counted round is left out."""
    values = sorted({row.get(column) for row in rows if row.get("good") is not None}, key=str)
    lines = [{column: value, **goodput([row for row in rows if row.get(column) == value], wanted)} for value in values]
    return sorted(lines, key=lambda line: (-line["rounds"], str(line[column])))


def share(part: int, whole: int) -> Optional[float]:
    return round(part / whole, 3) if whole else None


def percentile(ordered: list[float], percent: float) -> Optional[float]:
    """The nearest-rank percentile of values already in order; None for none."""
    if not ordered:
        return None
    rank = max(1, -(-len(ordered) * percent // 100))             # the ceiling, without a float library
    return round(ordered[int(rank) - 1], 1)
