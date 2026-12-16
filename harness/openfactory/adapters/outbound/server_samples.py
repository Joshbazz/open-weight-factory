"""The model server's counters as a session's pod bundle kept them, under names no engine owns.

pod/sampler.sh writes the server's /metrics every few seconds to <record>/pod/metrics/*.prom.jsonl, one line per
moment: {"ts": seconds, "m": {series: value}}. A series is named the way its engine names it, with its labels.
Here each is given the name domain/serving.py reads, by the last part of the engine's own name, so a second
engine is one more entry in the two tables below when its names differ. A series with several label sets (one per
reason a request ended) is summed.

Which file belongs to a round is settled by time: the one whose samples cover the round's own clock.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TOTALS = {"generation_tokens_total": "tokens_out",
          "prompt_tokens_total": "tokens_in",
          "prompt_tokens_cached_total": "tokens_cached",
          "request_success_total": "done",
          "num_requests_running": "running",
          "num_requests_waiting": "waiting"}
TIMED = {"time_to_first_token_seconds": "ttft",
         "inter_token_latency_seconds": "itl",
         "e2e_request_latency_seconds": "e2e",
         "request_queue_time_seconds": "queue"}


def neutral(moment: dict) -> dict:
    """One line of the file as one sample."""
    sample = {"t": moment["ts"]}
    sums, counts = {}, {}
    for series, value in moment.get("m", {}).items():
        name = re.sub(r"\{.*", "", series).split(":")[-1]
        if name in TOTALS:
            sample[TOTALS[name]] = sample.get(TOTALS[name], 0) + value
        for timed, ours in TIMED.items():
            if name == timed + "_sum":
                sums[ours] = sums.get(ours, 0) + value
            elif name == timed + "_count":
                counts[ours] = counts.get(ours, 0) + value
    for ours in sums:
        sample[ours] = [sums[ours], counts.get(ours, 0)]
    return sample


class ServerSamples:
    def __init__(self, records: Path):
        """`records` is runs/records: every session's folder is looked in, once, for the span of time it covers."""
        self.files = []
        for file in sorted(Path(records).glob("*/pod/metrics/*.prom.jsonl")):
            lines = file.read_text(errors="replace").splitlines()
            ends = [stamp(line) for line in (lines[:1] + lines[-1:])]
            if len(ends) == 2 and None not in ends:
                self.files.append((ends[0], ends[1], file))

    def during(self, start: float, end: float) -> list[dict]:
        """The samples taken between two moments, from the file that covers the most of that time; [] for none."""
        overlap = lambda span: min(span[1], end) - max(span[0], start)
        covering = [span for span in self.files if overlap(span) > 0]
        if not covering:
            return []
        _, _, file = max(covering, key=overlap)
        samples = []
        for line in file.read_text(errors="replace").splitlines():
            at = stamp(line)
            if at is not None and start <= at <= end:
                samples.append(neutral(json.loads(line)))
        return samples

    def price_during(self, start: float) -> float | None:
        """Dollars an hour of the machine a round ran on, from the clock of the session whose samples cover its
        start; None when that session did not record a price."""
        for first, last, file in self.files:
            clock = file.parents[2] / "clock.json"
            if first <= start <= last and clock.exists():
                return json.loads(clock.read_text()).get("usd_per_hour")
        return None


def stamp(line: str):
    """A line's time without reading the whole line as JSON: it is the first thing in it."""
    found = re.match(r'\{"ts": ?([0-9.]+)', line)
    return float(found.group(1)) if found else None
