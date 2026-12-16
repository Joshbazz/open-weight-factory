"""Stage 1, build: one session per plan part, all at once, then the parts are put together.

    Ticket + Plan  ->  one SessionRequest per part  ->  Builder  ->  Workspace.join  ->  BuildResult
                                                                 (and the first entries in the build notes)

Nothing here knows about ssh, the pod or git: the job carries a Builder and a Workspace.
"""
from __future__ import annotations

import ast
import re
from dataclasses import replace
from typing import Optional

from ..domain.records import (Assembly, BuildResult, PartJoin, Plan, PlanPart, SessionLimits, SessionRequest,
                              SessionResult, Ticket)
from ..domain.notes import decisions_of
from ..domain.prompts import Prompts
from ..ports import Workspace
from .job import Job
from .tracing import stage

BUILD_LIMITS = SessionLimits(timeout_s=45 * 60, first_edit_s=20 * 60, read_budget=45, nudge_s=10 * 60,
                             stall_tokens=20_000)
REASONING_TAIL = 60_000        # characters of a stopped part's reasoning its restart is shown (~15k tokens)
OUTLINE_MIN_LINES = 150         # only files at least this long get a map
OUTLINE_MAX_FILES = 4
OUTLINE_MAX_ROWS = 70


@stage("build")
def build(job: Job, limits: SessionLimits = BUILD_LIMITS) -> BuildResult:
    ticket, plan, prompts = job.ticket, job.plan, job.ports.prompts
    builder, workspace, notes = job.ports.builder, job.ports.workspace, job.ports.notes
    if job.settings.keep_reasoning:
        limits = replace(limits, force_write=True)
    if job.settings.build_nudge_s:
        limits = replace(limits, nudge_s=job.settings.build_nudge_s)
    if job.settings.build_first_edit_s:
        limits = replace(limits, first_edit_s=job.settings.build_first_edit_s)

    # The build notes start with what each part promised the others.
    for part in plan.parts:
        notes.add("planner", "interface", part=part.id, provides=list(part.provides), contract=[])

    # One session per part, all started together.
    instructions = {}
    for part in plan.parts:
        outline = outline_for(ticket, part, workspace, prompts)
        instructions[part.id] = part_instructions(plan, part, prompts, outline)
    first = builder.run([SessionRequest(job.session(part_id), "build", text + prompts.decisions, limits)
                         for part_id, text in instructions.items()])
    sessions = {part_id: first[job.session(part_id)] for part_id in instructions}

    # A part stopped with nothing written is started once more, before anything is judged (decision 25).
    first_tries = {part_id: session for part_id, session in sessions.items() if session.stopped_empty}
    if first_tries:
        second = builder.run([restart_request(job, part_id, stopped, instructions[part_id], limits)
                              for part_id, stopped in first_tries.items()])
        sessions.update({part_id: second[job.session(f"{part_id}2")] for part_id in first_tries})

    # The parts are joined into one change, and the notes go on with what each builder says it decided.
    change, applied = workspace.join(ticket, {part_id: session.diff for part_id, session in sessions.items()})
    for part_id, session in sessions.items():
        notes.add("builder", "decisions", part=part_id, status=report_status(session.report),
                  items=decisions_of(session.report))
    return BuildResult(change=change, assembly=assembly(plan, sessions, applied), sessions=sessions,
                       first_tries=first_tries, report=joined_report(sessions))


def restart_request(job: Job, part_id: str, stopped: SessionResult, instructions: str,
                    limits: SessionLimits) -> SessionRequest:
    """The second start of a part: its own instructions again, with a note first on how the first try ended."""
    prompts = job.ports.prompts
    told = (restart_note(stopped, prompts, job.settings.keep_reasoning) + instructions + prompts.decisions)
    return SessionRequest(job.session(f"{part_id}2"), "build", told, limits)


# ------------------------------------------------------------------------------------- what a builder is told


def part_instructions(plan: Plan, part: PlanPart, prompts: Prompts, outline: str = "") -> str:
    """The contract for one part: what it owns, what it must provide, and what the other parts will provide."""
    others = [o for o in plan.parts if o is not part]
    return outline + prompts.part.format(
        n=len(plan.parts), id=part.id, title=part.title, scope=part.scope,
        write=bullets(part.write_files), read=bullets(part.read_files), provides=bullets(part.provides),
        constraints=bullets(part.constraints), where=bullets(part.where),
        relies=bullets(f"(part {o.id}) {p}" for o in others for p in o.provides),
        others=bullets(f"part {o.id}: {o.title} ({', '.join(o.write_files)})" for o in others),
        integration=plan.integration or "(none stated)", acceptance=bullets(part.acceptance)) + prompts.pitfalls


def restart_note(first: SessionResult, prompts: Prompts, keep_reasoning: bool = False) -> str:
    """How the first try ended. With LAB_KEEP_REASONING, also what it had worked out (its last REASONING_TAIL
    characters), so the second start goes on from that plan instead of planning again from nothing (S48)."""
    note = prompts.restart.format(mins=round(first.seconds / 60), why=first.stopped_reason)
    if keep_reasoning and first.reasoning.strip() and prompts.restart_notes:
        note += prompts.restart_notes.format(notes=first.reasoning.strip()[-REASONING_TAIL:])
    return note


def bullets(items) -> str:
    return "\n".join(f"  - {x}" for x in items) or "  - (none)"


def outline_for(ticket: Ticket, part: PlanPart, workspace: Workspace, prompts: Prompts) -> str:
    """A def-by-def map, with line ranges, of each long Python file the part writes or reads, as it is at the base.
    Without it a builder spends its first minutes finding its way around (S26: 87 search calls in one part)."""
    maps = []
    for entry in part.write_files + part.read_files:
        path = str(entry).split(" ")[0].strip("`")
        if not path.endswith(".py") or "/tests/" in path:
            continue
        text = workspace.read_at_base(ticket, path)
        if text is None or text.count("\n") < OUTLINE_MIN_LINES:
            continue
        rows = outline_of(text)
        if rows:
            maps.append(f"`{path}` ({text.count(chr(10))} lines)\n" + "\n".join(rows))
    return prompts.outline.format(maps="\n\n".join(maps[:OUTLINE_MAX_FILES])) if maps else ""


def outline_of(source: str, limit: int = OUTLINE_MAX_ROWS) -> list[str]:
    """One row per top-level function, class (with its methods) and constant: `first-last name(arguments)`."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    def signature(fn) -> str:
        a = fn.args
        names = ([x.arg for x in a.posonlyargs + a.args] + (["*" + a.vararg.arg] if a.vararg else [])
                 + [x.arg for x in a.kwonlyargs] + (["**" + a.kwarg.arg] if a.kwarg else []))
        return f"{fn.name}({', '.join(names)})"

    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    rows = []
    for node in tree.body:
        if isinstance(node, functions):
            rows.append(f"  {node.lineno}-{node.end_lineno} {signature(node)}")
        elif isinstance(node, ast.ClassDef):
            rows.append(f"  {node.lineno}-{node.end_lineno} class {node.name}")
            methods = [c for c in node.body if isinstance(c, functions)]
            rows += [f"    {c.lineno}-{c.end_lineno} {signature(c)}" for c in methods]
        elif is_a_constant(node):
            rows.append(f"  {node.lineno} {', '.join(x.id for x in node.targets)} = ...")
    if len(rows) > limit:
        return rows[:limit] + [f"  ... and {len(rows) - limit} more"]
    return rows


def is_a_constant(node) -> bool:
    """A top-level assignment to names written in capitals: `RATE = 2`."""
    return isinstance(node, ast.Assign) and all(isinstance(x, ast.Name) and x.id.isupper() for x in node.targets)


# ---------------------------------------------------------------------------------- what came back, summed up


def assembly(plan: Plan, sessions: dict[str, SessionResult], applied: dict[str, str]) -> Assembly:
    """Who changed what. A part that changed a file it does not own is recorded, and so are two parts that
    changed one file."""
    parts, same_file, first_to_change = {}, [], {}
    for part_id in sorted(sessions):
        files = files_in(sessions[part_id].diff)
        for file in files:
            if file in first_to_change:
                same_file.append(f"{file}: parts {first_to_change[file]} and {part_id}")
            first_to_change.setdefault(file, part_id)
        owned = plan.part(part_id).write_files
        parts[part_id] = PartJoin(applied=applied[part_id], files=files,
                                  out_of_scope=tuple(file for file in files if file not in owned),
                                  report_status=report_status(sessions[part_id].report))
    return Assembly(parts=parts, same_file=tuple(same_file))


def joined_report(sessions: dict[str, SessionResult]) -> str:
    return "\n\n".join(f"## Part {pid}\n\n{sessions[pid].report}" for pid in sorted(sessions))


def report_status(report: str) -> Optional[str]:
    """The word after `STATUS:` in a session's closing report ("done", "partial", ...), or None."""
    found = re.search(r"STATUS\W*:\s*\**\s*([a-z]+)", report, re.I)
    return found.group(1) if found else None


def files_in(diff: str) -> tuple[str, ...]:
    return tuple(re.findall(r"^diff --git a/(\S+)", diff, re.M))
