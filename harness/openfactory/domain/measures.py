"""The figures the experiment compares, read from one run's spans. Pure: rows in, figures out.

The rows are those of the production factory's span table. The factory's own runs and the lab's are read by this same
function, so a comparison between them is never between two ways of counting. Every figure is computed here
from the rows; nothing is typed in by hand.
"""
from __future__ import annotations

import collections
import hashlib
import json
from typing import Optional

STEPS = ("claim", "workspace", "prep", "build", "gates", "test", "push", "open_prs", "verify", "finish")


def run_span(rows: list[dict]) -> Optional[dict]:
    """The root span a factory's span builder gives a run, named `<the factory's name>.run`. None when the rows
    have none (a trace that no span builder made)."""
    return next((row for row in rows if row["name"].endswith(".run")), None)


def measures(rows: list[dict]) -> dict:
    """Needs the factory span builder's root span (`<the factory's name>.run`): its cost and clock are the run's."""
    spans = Spans(rows)
    run = run_span(rows)
    about = run["attributes"]
    sessions = sorted(spans.named["claude.session"], key=lambda row: row["started_at"])
    return {"run_id": about.get("loop.run_id"),
            "trace_id": run["trace_id"],
            "ticket": about.get("ticket.key"),
            "outcome": about.get("loop.outcome"),
            "run_cost_total_usd": about.get("cost.total_usd"),
            "started_utc": run["started_at"],
            "ended_utc": run["ended_at"],
            "wall_s": seconds(run),
            "spans": len(rows),
            "steps_s": {step: [seconds(row) for row in spans.named[step]] for step in STEPS},
            "test_spans": [test_run(row) for row in spans.named["test"]],
            "gates": {key: value for row in spans.named["gates"] for key, value in row["attributes"].items()
                      if key.startswith("gate.")},
            "containers": [container(row) for row in spans.named["container"]],
            "sessions": [session_figures(spans, session) for session in sessions]}


class Spans:
    """The rows of one run, findable by name and by parent."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.named, self.children = collections.defaultdict(list), collections.defaultdict(list)
        for row in rows:
            self.named[row["name"]].append(row)
            self.children[row["parent_span_id"]].append(row)

    def under(self, span: dict, name: str) -> list[dict]:
        """Every span called `name` anywhere below `span`."""
        found, to_visit = [], [span["span_id"]]
        while to_visit:
            for child in self.children[to_visit.pop()]:
                if child["name"] == name:
                    found.append(child)
                to_visit.append(child["span_id"])
        return found

    def name_of(self, span_id) -> Optional[str]:
        return next((row["name"] for row in self.rows if row["span_id"] == span_id), None)


def seconds(row: dict) -> float:
    return round((row["duration_ms"] or 0) / 1000, 1)


def test_run(row: dict) -> dict:
    """A test span's own `test.*` attributes, and how long it took."""
    return {key: value for key, value in row["attributes"].items() if key.startswith("test")} | {"s": seconds(row)}


def container(row: dict) -> dict:
    about = row["attributes"]
    return {"role": about.get("container.role"), "s": seconds(row), "exit": about.get("container.exit_code"),
            "cpus": about.get("container.cpus"), "memory": about.get("container.memory"),
            "image": about.get("container.image")}


def session_figures(spans: Spans, session: dict) -> dict:
    """One model session: its tokens, its cost, how full its context got, and what its tool calls cost in time."""
    about = session["attributes"]
    turns = sorted(spans.under(session, "claude.turn"), key=lambda row: row["started_at"])
    tools = spans.under(session, "claude.tool")
    context = [context_tokens(turn) for turn in turns]
    per_tool = time_per_tool(tools)
    by_most_time = sorted(per_tool.items(), key=lambda item: -item[1][1])
    prompt = about.get("prompt") or ""
    token_counts = ("usage.input_tokens", "usage.output_tokens", "usage.cache_read_tokens",
                    "usage.cache_creation_tokens")
    return {"under_step": spans.name_of(session["parent_span_id"]),
            "model": about.get("model"),
            "claude_code_version": about.get("claude_code_version"),
            "started_utc": session["started_at"],
            "wall_s": seconds(session),
            "api_duration_ms": about.get("duration_ms"),
            "num_turns": about.get("num_turns"),
            "turn_spans": len(turns),
            "is_error": about.get("is_error"),
            "terminal_reason": about.get("terminal_reason"),
            "permission_denials": about.get("permission_denials"),
            "tokens": {key.split(".")[1]: about.get(key) for key in token_counts},
            "total_cost_usd": about.get("total_cost_usd"),
            "modelUsage": about.get("modelUsage"),
            "peak_context_tokens": max(context) if context else None,
            "last_turn_context_tokens": context[-1] if context else None,
            "tool_calls": len(tools),
            "tool_seconds_total": round(sum(time for _, time in per_tool.values()), 1),
            "tools": {name: {"calls": calls, "seconds": round(time, 1)} for name, (calls, time) in by_most_time},
            "prompt_chars": len(prompt),
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}


def context_tokens(turn: dict) -> int:
    """What the model was given on one turn: new input, plus what was read from and written to the cache."""
    about = turn["attributes"]
    return ((about.get("input_tokens") or 0) + (about.get("cache_read_input_tokens") or 0)
            + (about.get("cache_creation_input_tokens") or 0))


def time_per_tool(tools: list[dict]) -> dict:
    """tool name -> [calls, seconds]. A shell call that runs the tests is counted apart, as "Bash: run-tests"."""
    per_tool = collections.defaultdict(lambda: [0, 0.0])
    for tool in tools:
        name = tool["attributes"].get("tool.name") or "?"
        given = tool["attributes"].get("tool.input")
        given = given if isinstance(given, str) else json.dumps(given)
        if name == "Bash" and given and "run-tests" in given:
            name = "Bash: run-tests"
        per_tool[name][0] += 1
        per_tool[name][1] += (tool["duration_ms"] or 0) / 1000
    return per_tool
