"""How the model server was doing while a round ran: the serving world's own measures, from the server's counters.

A sample is the server's counters at one moment, under names no engine owns (the adapter that reads an engine's
metrics gives them these names):

    t                           when, in seconds
    tokens_out, tokens_in, tokens_cached, done      running totals
    running, waiting            requests being served, and queued, at that moment
    ttft, itl, e2e, queue       each a (sum of seconds, how many) pair, running totals

Every figure here is a difference between two samples: what happened between them.

    tokens_per_s      system throughput: tokens written per second, all sessions together
    requests_per_min  requests the server finished
    ttft_s            mean time to the first token: with a warm prefix cache, mostly waiting for a slot
    itl_ms            mean gap between tokens: how much sessions sharing the machine slow each other
    e2e_request_s     mean time for one whole request
    queue_s           mean time a request waited before it was served
    cache_hit_share   of the tokens read, the share the server already had
    waiting_share     of the samples, the share with any request queued

These explain why a round was fast or slow. They do not say whether it was any good: that is goodput.
"""
from __future__ import annotations

from typing import Optional

PAIRS = ("ttft", "itl", "e2e", "queue")


def serving_summary(samples: list[dict]) -> dict:
    """The whole window as one line; every figure None when there are fewer than two samples."""
    names = ("server_tokens_per_s", "server_requests", "requests_per_min", "ttft_s", "itl_ms", "e2e_request_s",
             "queue_s", "cache_hit_share", "peak_running", "waiting_share")
    if len(samples) < 2:
        return dict.fromkeys(names)
    first, last = samples[0], samples[-1]
    seconds = last["t"] - first["t"]
    gained = lambda key: grew(first.get(key), last.get(key))
    read, cached, written, done = gained("tokens_in"), gained("tokens_cached"), gained("tokens_out"), gained("done")
    itl = mean_between(first, last, "itl")
    return {"server_tokens_per_s": per(written, seconds, 1),
            "server_requests": done,
            "requests_per_min": per(done, seconds / 60, 2),
            "ttft_s": mean_between(first, last, "ttft"),
            "itl_ms": round(itl * 1000, 1) if itl is not None else None,
            "e2e_request_s": mean_between(first, last, "e2e"),
            "queue_s": mean_between(first, last, "queue"),
            "cache_hit_share": per(cached, read, 3),
            "peak_running": max(sample.get("running") or 0 for sample in samples),
            "waiting_share": round(sum((sample.get("waiting") or 0) > 0 for sample in samples) / len(samples), 3)}


def serving_in_time(samples: list[dict], zero: float, every_s: float = 30) -> list[dict]:
    """The window in steps of `every_s`, seconds counted from `zero`: for each step the tokens per second written
    in it, the mean gap between tokens, and the most requests running and waiting at any sample in it."""
    points, opened = [], None
    busiest = {"running": 0, "waiting": 0}
    for sample in samples:
        opened = opened or sample
        for key in busiest:
            busiest[key] = max(busiest[key], sample.get(key) or 0)
        seconds = sample["t"] - opened["t"]
        if seconds < every_s:
            continue
        itl = mean_between(opened, sample, "itl")
        points.append({"at": round(sample["t"] - zero, 1),
                       "tokens_per_s": per(grew(opened.get("tokens_out"), sample.get("tokens_out")), seconds, 1),
                       "itl_ms": round(itl * 1000, 1) if itl is not None else None,
                       **busiest})
        opened, busiest = sample, {"running": 0, "waiting": 0}
    return points


def grew(before: Optional[float], after: Optional[float]) -> Optional[float]:
    """How much a running total grew. None when either end is missing, or it went down (the server restarted)."""
    if before is None or after is None or after < before:
        return None
    return after - before


def mean_between(first: dict, last: dict, pair: str) -> Optional[float]:
    """The mean of what was observed between two samples, from a (sum, count) pair of running totals."""
    total = grew((first.get(pair) or [None, None])[0], (last.get(pair) or [None, None])[0])
    how_many = grew((first.get(pair) or [None, None])[1], (last.get(pair) or [None, None])[1])
    return round(total / how_many, 4) if total is not None and how_many else None


def per(amount: Optional[float], of: Optional[float], digits: int) -> Optional[float]:
    return round(amount / of, digits) if amount is not None and of else None
