"""Reading what a session left behind on the pod: its log (builder.jsonl) and the harness's own notes about it.

The log is one JSON object per line, in the format both agent programs write (Claude Code and DeepSeek Harness).
A line of type "result" closes a turn and carries the agent's final text.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator, Optional

from ...domain.records import SessionResult
from .session_reasoning import reasoning_of


NEVER_FINISHED = {"rc": 124, "final_reason": "timed_out_waiting", "timed_out": True}
POD_FAILURE = re.compile(r"ECONNREFUSED|ECONNRESET|Connection error|API Error: 5\d\d")


def result_lines(log: Path) -> Iterator[dict]:
    """The log's lines of type "result", in order. A line that is not JSON is passed over."""
    if not log.exists():
        return
    for line in log.read_text(errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("type") == "result":
            yield row


def answer_of(turns: list) -> dict:
    """The session's structured answer. The `claude` command puts it in the last result line when the model gave
    it the way the command asks. A model that wrote the JSON as its final text instead is read from that text:
    the whole text, or what lies from its first brace to its last. Neither: {}."""
    if not turns:
        return {}
    given = turns[-1].get("structured_output")
    if isinstance(given, dict) and given:
        return given
    text = turns[-1].get("result") or ""
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1]):
        try:
            read = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(read, dict):
            return read
    return {}


def report_from(log: Path) -> str:
    """The session's closing report: the last final text that carries a STATUS line, else the last final text."""
    texts = [row.get("result") or "" for row in result_lines(log)]
    with_a_status = [text for text in texts if "STATUS:" in text]
    if with_a_status:
        return with_a_status[-1]
    return texts[-1] if texts else ""


def stopped_reason(out: Path) -> Optional[str]:
    """Why the harness stopped the session, or None when it ended by itself."""
    stopped = out / "stopped.json"
    if not stopped.exists():
        return None
    return json.loads(stopped.read_text()).get("reason") or "stopped"


def read_session(out: Path, session_id: str) -> SessionResult:
    """Everything one session left in its out/ folder, as a SessionResult. A session that never wrote done.json
    was not seen to finish: it is recorded as timed out while waiting."""
    done = out / "done.json"
    raw = json.loads(done.read_text()) if done.exists() else NEVER_FINISHED
    text_of = lambda file: file.read_text(errors="replace") if file.exists() else ""
    stopped = stopped_reason(out)
    return SessionResult(id=session_id,
                         exit_code=raw.get("rc", -1),
                         reason=raw.get("final_reason", ""),
                         seconds=raw.get("s") or 0.0,
                         started=raw.get("start") or 0.0,
                         ended=raw.get("end") or 0.0,
                         timed_out=bool(raw.get("timed_out")),
                         diff=text_of(out / "change.diff"),
                         report=report_from(out / "builder.jsonl"),
                         stopped_reason=stopped,
                         reasoning=reasoning_of(out, session_id) if stopped else "",
                         review_file=text_of(out / "REVIEW_FINDINGS.json"),
                         folder=str(out))


def validity(outs: list[Path]) -> dict:
    """Does this run count? Not if a session ended on a connection or server error: that is the pod failing, not
    the model. A session that ran out of context is the model's own limit and is a counted result."""
    pod_failed, overflow, loops, stops, nudges, compactions = [], [], [], [], [], 0
    reason_in = lambda file: json.loads(file.read_text()).get("reason")
    for out in outs:
        name = out.parent.name
        log = out / "builder.jsonl"
        text = log.read_text(errors="replace") if log.exists() else ""
        turns = list(result_lines(log))
        last_said = str(turns[-1].get("result")) if turns else ""

        if not turns:
            pod_failed.append(f"{name}: no result event")
        elif turns[-1].get("is_error") and "exceeds the available context size" in last_said:
            overflow.append(f"{name}: {last_said[:160]}")
        elif turns[-1].get("is_error"):
            pod_failed.append(f"{name}: session ended in error ({last_said[:120]})")
        if POD_FAILURE.search(text):
            pod_failed.append(f"{name}: connection or server error in the session")

        compactions += len(re.findall(r'"subtype":\s*"compact_boundary"', text))
        if (out / "stopped.json").exists():
            stops.append(f"{name}: {reason_in(out / 'stopped.json')}")
        if (out / "nudge.json").exists():
            nudges.append(f"{name}: {reason_in(out / 'nudge.json')}")
        if (out / "loop.json").exists():
            loops.append(f"{name}: stopped by the loop guard")
    return {"valid": not pod_failed,
            "why": pod_failed,
            "context_overflow": overflow,
            "loop_stops": loops,
            "time_stops": stops,
            "read_nudges": nudges,
            "compactions": compactions}
