"""Rules for a plan: what the planner's answer is tidied into, what is counted about it, and when it is refused.

Pure. A plan here is the planner's own JSON (its parts are called "shards" there): it is checked as written,
before it becomes a Plan record that a round is built from.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional, Sequence

MAX_SOURCE_FILES = 2            # a part changes at most two existing source files ...
LONG_FILE_LINES = 800           # ... at most one of them longer than this (decision 25)
LOOKS_LIKE_CODE = re.compile(r"```|^\s*(def |class |import |return |if .*:$|for .*:$)", re.M)


def tidy(raw: dict, repo: str, repos: Sequence[str] = ()) -> tuple[dict, list[str]]:
    """File names made relative to the repo root; for a ticket of several repos (`repos`), relative to the work
    folder, so each starts with its repo's name. -> (the plan, files two parts both own)."""
    owner, overlap = {}, []
    relative = (lambda f: under_a_repo(f, repos)) if repos else (lambda f: f.split(f"{repo}/", 1)[-1].lstrip("/"))
    for part in raw.get("shards", []):
        for key in ("write_files", "read_files"):
            part[key] = [relative(f) for f in part.get(key, [])]
        for f in part["write_files"]:
            if f in owner:
                overlap.append(f"{f}: {owner[f]} and {part['id']}")
            owner[f] = part["id"]
    return raw, overlap


def under_a_repo(path: str, repos: Sequence[str]) -> str:
    """"/x/root/work/other-repo/a.py" -> "other-repo/a.py". A path naming no repo is kept as given."""
    parts = path.strip("/").split("/")
    for at, name in enumerate(parts):
        if name in repos:
            return "/".join(parts[at:])
    return path.lstrip("/")


def source_files(part: dict) -> list[str]:
    """The files of a part that count for its size: not tests, not docs."""
    is_source = lambda file: "/tests/" not in file and not file.startswith("docs/") and not file.endswith(".md")
    return [file for file in part["write_files"] if is_source(file)]


def too_big(raw: dict, lines_at_base: Callable[[str], int]) -> list[str]:
    """The size rule the planner prompt states, checked here. A builder given a big part spends its time finding
    its way around (S8). `lines_at_base(path)` is a file's line count at the ticket's base, 0 for a new file."""
    refused = []
    for part in raw.get("shards", []):
        lines = {f: lines_at_base(f) for f in source_files(part)}
        long_ones = [f for f, n in lines.items() if n > LONG_FILE_LINES]
        if len(lines) > MAX_SOURCE_FILES or len(long_ones) > 1:
            size_of = lambda file, n: f"{file.split('/')[-1]}: {n} lines" if n else f"{file.split('/')[-1]}: new"
            sizes = ", ".join(size_of(file, n) for file, n in lines.items())
            refused.append(f"part {part['id']} changes {len(lines)} source files ({sizes}); "
                           f"the limit is two, with at most one over 800 lines")
    return refused


def check(ticket_id: str, raw: dict, overlap: list[str], usage: dict, lines_at_base: Callable[[str], int]) -> dict:
    """What is counted about a plan, in the shape of the planner's check.json."""
    parts = raw.get("shards", [])
    everything_written = "\n".join(
        "\n".join([p.get("scope", "")] + p.get("provides", []) + p.get("constraints", []) + p.get("where", []))
        for p in parts)

    def not_tests(part: dict) -> list[str]:
        return [file for file in part["write_files"] if "/tests/" not in file]

    def files_no_where_line_names(part: dict) -> list[str]:
        where = part.get("where", [])
        return [file for file in part["write_files"] if not any(file.split("/")[-1] in line for line in where)]

    return {"ticket": ticket_id,
            "parts": len(parts),
            "file_overlap": overlap,
            "files_per_part": {p["id"]: len(p["write_files"]) for p in parts},
            "source_files_per_part": {p["id"]: len(not_tests(p)) for p in parts},
            "constraints_per_part": {p["id"]: len(p.get("constraints", [])) for p in parts},
            "where_per_part": {p["id"]: len(p.get("where", [])) for p in parts},
            "write_files_without_where": {p["id"]: files_no_where_line_names(p) for p in parts},
            "code_hits": len(LOOKS_LIKE_CODE.findall(everything_written)),
            "plan_chars": len(json.dumps(raw)),
            **usage,
            "too_big": too_big(raw, lines_at_base)}


def refusal_note(broken: list[str]) -> Optional[str]:
    """What the planner is told when its first plan breaks the size rule. It gets one more try."""
    if not broken:
        return None
    return ("\n## Your first plan was refused\n\nIt broke the size rule under \"Small parts\":\n\n"
            + "\n".join(f"- {x}" for x in broken)
            + "\n\nPlan again from the start so every part obeys these rules; use up to five parts.\n")
