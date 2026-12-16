"""The agent programs a builder session can run in, and what the harness needs to know about each.

The agent program is what turns the model into a worker on the pod: it gives the model its tools, runs its
loop, and writes down what it did. Today that is the DeepSeek Harness (`dsh`); Claude Code pointed at the pod's
model was used before it. A harness version picks one with `LAB_HARNESS`.

What differs between them, and so lives here and nowhere else:
    the builder prompt it is given          a file in prompts/
    its own event log, and how to read it   one line per step and per tool call, in a format of its own
    how to ask what version it is           for the session's record of the pod

What they share, and every agent program must do: write `builder.jsonl` in its session's out/ folder, one JSON
object per line, with a line of type "result" closing each turn (adapters/outbound/session_log.py reads it), and
leave `done.json` when it ends.

To add one:
    1. pod/agent-<name>.sh, which runs it on a session's folder (and pod/install-agent-<name>.sh if it needs
       installing), both named in pod_kit.SCRIPTS so the kit carries them
    2. prompts/builder.<name>.md
    3. an entry in AGENT_PROGRAMS below, with a reader for its event log if it writes one
    4. a harness version file whose round_env and pod_env set LAB_HARNESS=<name>

Nothing else changes: pod/session-up.sh installs the kit's agent-<name>.sh, pod/run-packet.sh starts it for a
packet that names it, and pod/podstat.py is told which event log to look for (since 2026-11-27, harness versions
v2 on; not yet run on a pod). podstat.py counts reads, edits and tests in dsh's event format only; a session of
another program is counted from builder.jsonl, which every program writes: its turns and its tokens. dsh's own
install is still a block inside session-up.sh.
"""
from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Optional


@dataclass(frozen=True)
class AgentProgram:
    name: str                               # as LAB_HARNESS names it, and meta.json's "harness"
    builder_prompt: str                     # the file in prompts/ a builder session's prompt is made from
    events_file: str                        # its own event log in a session's out/ folder; "" when it writes none
    read_steps: Callable[[Optional[Path]], Iterator[tuple]]     # that log as (span name, start, end, attributes)
    version: str                            # a shell command, run on the pod, that prints its version
    settings_shown: tuple[str, ...] = ()    # more shell commands, for the record of how it was set up


def dsh_steps(events: Optional[Path]):
    """The agent program's event log as spans: one `agent.step` per model step (tokens in and out) and one
    `agent.tool` per tool call (which tool, how long). -> (name, start, end, attributes) for each."""
    if not events or not events.exists():
        return
    step_started, call_started = {}, {}
    for line in events.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind, at = event.get("type"), event.get("ts")
        if at is None:
            continue
        step_edge = event.get("phase") if kind == "status" else None

        if step_edge == "step_start":
            step_started[event.get("step")] = at
        elif step_edge == "step_end" and event.get("step") in step_started:
            usage = literal(event.get("usage"))
            tokens = {"step": event["step"],
                      "input_tokens": usage.get("inputTokens"),
                      "output_tokens": usage.get("outputTokens"),
                      "total_tokens": usage.get("totalTokens")}
            yield "agent.step", step_started.pop(event["step"]), at, tokens
        elif kind == "tool_call":
            call_started[event.get("callId")] = (at, event.get("tool"))
        elif kind == "tool_result" and event.get("callId") in call_started:
            started, tool = call_started.pop(event["callId"])
            yield "agent.tool", started, at, {"tool": tool, "status": event.get("status")}


def literal(text) -> dict:
    """The agent program writes some fields as Python literals, not JSON."""
    try:
        value = ast.literal_eval(text) if isinstance(text, str) else text
        return value if isinstance(value, dict) else {}
    except (ValueError, SyntaxError):
        return {}


def no_steps(events: Optional[Path]):
    """An agent program with no event log of its own: its sessions have no steps under them in the trace."""
    return iter(())


DSH = AgentProgram(
    name="dsh",
    builder_prompt="builder.dsh.md",
    events_file="dsh-events.jsonl",
    read_steps=dsh_steps,
    version="cat /home/builder/dsh/node_modules/@deepseek-ai/dsh/package.json 2>/dev/null | grep '\"version\"'",
    settings_shown=("echo '== dsh patch'", "cat /root/lab-env/dsh.patch.yml"))

CLAUDE_CODE = AgentProgram(
    name="claude",
    builder_prompt="builder.qwen.md",
    events_file="",
    read_steps=no_steps,
    version="claude --version 2>/dev/null")

AGENT_PROGRAMS = {program.name: program for program in (DSH, CLAUDE_CODE)}


def agent_named(name: str) -> AgentProgram:
    if name not in AGENT_PROGRAMS:
        raise ValueError(f"no agent program called {name!r}: this harness knows {', '.join(sorted(AGENT_PROGRAMS))}")
    return AGENT_PROGRAMS[name]


def agent_of(version: dict) -> AgentProgram:
    """The agent program a harness version runs its sessions in: its round_env's LAB_HARNESS."""
    return agent_named(version.get("round_env", {}).get("LAB_HARNESS", "dsh"))
