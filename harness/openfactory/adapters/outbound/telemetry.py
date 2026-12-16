"""What a round leaves for later study, beyond its own records.

    env.json        everything that decided how the round behaved, written once at its start
    spans.jsonl     every session of the round as spans, built with the factory's own span builder, so a lab run
                    and a factory run are read by the same code
    measures.json   the figures the experiment compares, read from those spans
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

from ...domain.measures import measures, run_span
from ...domain.records import Ticket
from ...settings import RoundSettings
from . import factory_code
from .session_log import result_lines
from .span_file import read_spans

HARNESS_DIR = Path(__file__).resolve().parents[3]


def snapshot_env(out: Path, version_id: str, version: dict, settings: RoundSettings, plan_file: Path, repo: Path,
                 harness: Path = HARNESS_DIR) -> None:
    """What a round ran with, written to <out>/env.json before it starts: the harness version and its switches,
    the lab commit and whether the tree was dirty (with the uncommitted diff), tool versions, and a hash of every
    file that shapes a round: code, pod scripts, prompts, tickets, the plan."""
    root = harness.parent

    def short_hash(file: Path):
        return hashlib.sha256(file.read_bytes()).hexdigest()[:16] if file.is_file() else None

    def text_hash(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    def said(*command) -> str:
        """A command's output, or a word on why there is none. A missing tool must not stop a round."""
        try:
            return subprocess.run(command, text=True, capture_output=True, timeout=20).stdout.strip()
        except Exception as error:
            return f"unavailable: {error.__class__.__name__}"

    uncommitted = said("git", "-C", str(root), "diff", "HEAD", "--", str(harness))
    shaping = [*sorted((harness / "openfactory").rglob("*.py")),
               *sorted((harness / "pod").glob("*.*")),
               *sorted((harness / "prompts").glob("*.*")),
               *sorted((root / "tickets").glob("*/*.md"))]
    record = {"at": time.time(),
              "argv": sys.argv,
              "harness_version": version_id,
              "env": version.get("round_env", {}),
              "pod_env": version.get("pod_env", {}),
              "settings": asdict(settings),
              "lab_commit": said("git", "-C", str(root), "rev-parse", "HEAD"),
              "lab_dirty": bool(uncommitted.strip()),
              "lab_dirty_diff_sha": text_hash(uncommitted) if uncommitted.strip() else None,
              "ops_origin_main": said("git", "-C", str(repo), "rev-parse", "origin/main"),
              "tools": {"claude": said("claude", "--version"), "docker": said("docker", "--version"),
                        "python": sys.version.split()[0], "os": said("uname", "-srm")},
              "files": {str(file.relative_to(root)): short_hash(file) for file in shaping},
              "plan": str(plan_file),
              "plan_sha": short_hash(plan_file)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "env.json").write_text(json.dumps(record, indent=1, default=str))
    if uncommitted.strip():
        (out / "lab-uncommitted.diff").write_text(uncommitted)


def write_spans(run: Path, ticket: Ticket, run_name: str, harness: Path = HARNESS_DIR) -> None:
    """The model sessions of a round as spans, in <run>/out/spans.jsonl, and the run's measures beside them.
    One step per session. A verifier session is given without its prompt: that file can hold the holdout checks."""
    out = run / "out"
    pairs = []
    for folder in sorted((run / "parts").iterdir()) if (run / "parts").is_dir() else []:
        log = folder / "out" / "builder.jsonl"
        if is_a_whole_session_log(log):
            prompt = folder / "packet" / "prompt.md"
            pairs.append(f"{step_of(folder.name)}#{folder.name}={log}:{prompt}")
    pairs += [f"verify#{log.stem}={log}" for log in sorted(out.glob("verifier*.jsonl"))]

    rows = factory_spans(ticket, f"lab003-{run_name}", pairs, out, harness)
    (out / "spans.jsonl").write_text("".join(json.dumps(row, default=str) + "\n" for row in rows))
    if run_span(rows) is not None:
        (out / "measures.json").write_text(json.dumps(measures(rows), indent=1))


def is_a_whole_session_log(log: Path) -> bool:
    """It is there, it opens with the agent program's "system" line, and it has at least one closed turn."""
    if not log.exists():
        return False
    opens_properly = re.search(r'"type":\s*"system"', log.read_text(errors="replace")[:4000])
    return bool(opens_properly) and any(True for _ in result_lines(log))


def factory_spans(ticket: Ticket, run_id: str, pairs: list[str], out: Path, harness: Path = HARNESS_DIR) -> list[dict]:
    """Spans for model sessions, built with the factory's own span builder (its `otel` module, unmodified, as it
    was at the ticket's base). Each pair is "step#name=session.jsonl[:prompt.md]" and becomes one step span with
    the session's `claude.session`, `claude.turn` and `claude.tool` spans under it. A step's start and end are
    the session's own first and last timestamps. Nothing is sent anywhere: the exporter's endpoint is empty."""
    if not factory_code.has(ticket, "otel", harness):
        return []                           # the kit has no span builder: a kit ticket's round keeps no spans
    otel = factory_code.module(ticket, "otel", harness)
    said = []
    tracer = otel.Tracer(run_id=run_id, key=ticket.id, shadow=True, out_dir=out, log=said.append, endpoint="")

    first = last = None
    for pair in pairs:
        step, _, rest = pair.partition("=")
        log, _, prompt = rest.partition(":")
        span = tracer.open(step.split("#")[0], {"lab.step": step, "lab.session_file": Path(log).name})
        tracer.stack.append(span)
        session = tracer.session(Path(log), Path(prompt) if prompt else None)
        tracer.stack.pop()

        if session is None:
            span.status, span.message = "error", "; ".join(said[-1:]) or "session not converted"
            tracer.end(span)
            continue
        # The step takes the session's own clock, not ours.
        span.start_ns, ended = session.start_ns, session.end_ns
        tracer.end(span)
        span.end_ns = ended
        first = min(first or span.start_ns, span.start_ns)
        last = max(last or ended, ended)

    tracer.close("lab", [], [], [])
    if first:
        tracer.root.start_ns, tracer.root.end_ns = first, last
    in_order = sorted(tracer.done, key=lambda span: (span.start_ns, span.span_id))
    return [span_row(span) for span in in_order]


def span_row(span) -> dict:
    """One of the factory span builder's spans, in the columns of `telemetry.spans`."""
    iso = lambda ns: dt.datetime.fromtimestamp(ns / 1e9, dt.timezone.utc).isoformat() if ns else None
    return {"trace_id": span.trace_id,
            "span_id": span.span_id,
            "parent_span_id": span.parent_id or None,
            "service": "lab-003",
            "name": span.name,
            "started_at": iso(span.start_ns),
            "ended_at": iso(span.end_ns),
            "duration_ms": round((span.end_ns - span.start_ns) / 1e6, 3) if span.end_ns else None,
            "status": span.status,
            "status_message": span.message or None,
            "attributes": span.attrs,
            "events": span.events}


def join_trace(out: Path, trace_id: str) -> int:
    """One file, one trace. The round's own spans were written to out/trace.jsonl as it ran; the verifier's
    session spans were then built by the factory's span builder under a trace id of their own (out/spans.jsonl).
    Those rows are moved into the round's trace: each verify step goes under the span of its judge and
    revision (its own seat's span in a panel), anything else under the round. -> how many rows the trace holds."""
    mine = read_spans(out / "trace.jsonl")
    theirs = read_spans(out / "spans.jsonl")
    judge_span_of = {row["attributes"].get("revision"): row["span_id"] for row in mine if row["name"] == "judge.judge"}
    seat_span_of = {(seat_of_span(row["name"]), row["attributes"].get("revision")): row["span_id"]
                    for row in mine if seat_of_span(row["name"])}
    my_root = next((row["span_id"] for row in mine if row["name"] in ("round", "examine")), None)
    their_root = next((row["span_id"] for row in theirs if not row["parent_span_id"]), None)

    for row in theirs:
        row["trace_id"] = trace_id
        if row["span_id"] == their_root:
            row["parent_span_id"] = my_root
        elif row["name"] == "verify":
            seat, revision = seat_and_revision(row["attributes"].get("lab.step", ""))
            under_the_judge = judge_span_of.get(revision, row["parent_span_id"])
            row["parent_span_id"] = seat_span_of.get((seat, revision), under_the_judge)

    rows = sorted(mine + theirs, key=lambda row: (row["started_at"], row["span_id"]))
    (out / "spans.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    (out / "trace.jsonl").unlink(missing_ok=True)

    # The measures were read from the verifier's rows before they were joined: name the trace they are in now.
    kept = out / "measures.json"
    if kept.exists():
        kept.write_text(json.dumps({**json.loads(kept.read_text()), "trace_id": trace_id}, indent=1))
    return len(rows)


def seat_and_revision(step: str) -> tuple[int, int]:
    """Which judge's session a verify step is, and of which revision, from the name of its log:
    "verify#verifier" is seat 1, revision 1; "verify#verifier-2" seat 1, revision 2; "verify#verifier-j3-2" is
    the third judge of a panel on revision 2."""
    seat, revision = 1, 1
    for piece in step.split("-")[1:]:
        if piece.startswith("j") and piece[1:].isdigit():
            seat = int(piece[1:])
        elif piece.isdigit():
            revision = int(piece)
    return seat, revision


def seat_of_span(name: str) -> int:
    """"judge.seat3.judge" is the span of a panel's third judge: 3. Any other span: 0."""
    is_a_seat = name.startswith("judge.seat") and name.endswith(".judge")
    return int(name[len("judge.seat"):-len(".judge")]) if is_a_seat else 0


def step_of(folder: str) -> str:
    """The step a session's spans are filed under. Reviewer and fix sessions count as build, as they always have,
    so the figures stay comparable with earlier runs."""
    if folder.startswith("repair"):
        return "repair"
    if folder.startswith("retry"):
        return "retry"
    return "build"
