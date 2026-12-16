"""The lab's evidence, and the rule that checks it against itself.

Every step of every experiment is one entry in an append-only ledger: when, the exact commands, every input and
output file with its sha256, the commits of the repos involved, the tool versions. A correction is a new entry,
never an edit. The audit re-reads every output file an entry names and says whether it is still what was recorded.

Pure: the ledger's rows and the facts about files arrive through a `Files` reader.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional, Protocol

# Where the paths in entries made before 2026-11-24 start from.
BEFORE_THE_RESTRUCTURE = "lab/experiments/003-capped-planner/"


class Files(Protocol):
    """What the audit needs to know about the disk and the repo's history."""

    def is_dir(self, path: str) -> bool: ...

    def exists(self, path: str) -> bool: ...

    def sha256(self, path: str) -> str: ...

    def in_history(self, paths: list[str], sha256: str) -> bool:
        """Is a version of this file with this hash in the repo's history, at any of these places?"""


@dataclass(frozen=True)
class Audit:
    lines: list[str]            # the table, and one line under a step for each file that fails
    failures: int               # files missing, or changed with the recorded version nowhere in git


def now_at(entry: dict, path: str, repo_root: str, moved: dict[str, str]) -> str:
    """Where a recorded path is today, from the repo root. An entry made after the restructure says so
    ("root": "repo"); an older one names paths from the old experiment folder, and `moved` maps those."""
    if entry.get("root") == "repo":
        return path
    if path.startswith(repo_root + "/"):
        # An old entry that recorded an absolute path inside this repo. The leading "/" is kept for the lookup:
        # the moved map's keys for repo-root paths have it.
        path = path[len(repo_root):]
        if_not_moved = path[1:]
    elif path.startswith("/"):
        return path
    else:
        if_not_moved = BEFORE_THE_RESTRUCTURE + path
    for old in sorted(moved, key=len, reverse=True):            # the longest match first: "lab/bin" before "lab"
        if path == old or path.startswith(old + "/"):
            return moved[old] + path[len(old):]
    return if_not_moved


def was_at(entry: dict, path: str, repo_root: str) -> str:
    if entry.get("root") == "repo":
        return path
    return path[len(repo_root) + 1:] if path.startswith(repo_root + "/") else BEFORE_THE_RESTRUCTURE + path


def audit(entries: list[dict], moved: dict[str, str], repo_root: str, files: Files, record_folders: list[str],
          sessions: list[str]) -> Audit:
    """One line per step, counting what became of each output file it names (see `what_became_of`), then the
    record folders no step names, then the sessions and steps there are."""
    # Which step wrote each path last, and which paths a step retired on purpose.
    last_writer, retired = {}, []
    for i, entry in enumerate(entries):
        for out in entry.get("outputs", []):
            last_writer[now_at(entry, out["path"], repo_root, moved)] = i
        retired += [(path.rstrip("/"), i) for path in entry.get("removed", [])]
    steps = {entry["step"] for entry in entries}

    lines = [f"{'step':10} {'outputs':>7} {'ok':>4} {'rewritten later':>15} {'missing':>7} {'changed':>7}"]
    failures = 0
    for i, entry in enumerate(entries):
        count = {"ok": 0, "later": 0, "missing": 0, "changed": 0}
        for out in entry.get("outputs", []):
            path = now_at(entry, out["path"], repo_root, moved)
            recorded_at = [was_at(entry, out["path"], repo_root), path]
            became, problem = what_became_of(out, path, recorded_at, files,
                                             fixed_later=entry["step"] + "-fix" in steps,
                                             rewritten_later=last_writer[path] != i,
                                             retired_later=was_retired_after(path, i, retired))
            count[became] += 1
            if problem:
                lines.append(f"   {problem}")
        failures += count["missing"] + count["changed"]
        lines.append(f"{entry['step']:10} {len(entry.get('outputs', [])):7} {count['ok']:4} {count['later']:15} "
                     f"{count['missing']:7} {count['changed']:7}")

    everything_named = " ".join(json.dumps(entry) for entry in entries)
    lines += [f"record folder named by no ledger entry: {folder}" for folder in record_folders
              if f"records/{folder}/" not in everything_named and f'records/{folder}"' not in everything_named]
    lines.append(f"sessions written up in runs/sessions/: {', '.join(sessions)} | "
                 f"ledger steps: {', '.join(entry['step'] for entry in entries)}")
    return Audit(lines, failures)


def was_retired_after(path: str, step_index: int, retired: list[tuple[str, int]]) -> bool:
    """A later step's `removed` list names this path, or a folder it was in."""
    return any(later > step_index and (path == gone or path.startswith(gone + "/")) for gone, later in retired)


def what_became_of(out: dict, path: str, recorded_at: list[str], files: Files, fixed_later: bool,
                   rewritten_later: bool, retired_later: bool) -> tuple[str, Optional[str]]:
    """One output file of one step. -> (the column it counts in, and the line to print when it fails).

        ok        it is there with the recorded hash, or it is a folder that is there
        later     a later step rewrote it; or it was edited since and the recorded version is in git; or a later
                  step retired it on purpose and the recorded version is in git; or its path was recorded wrongly
                  and a "<step>-fix" step followed
        missing   it is gone and no step says why, or it was recorded without a hash          (a failure)
        changed   it differs and the recorded version is nowhere to be found                  (a failure)
    """
    recorded_badly = out["path"].startswith("/") or out.get("missing")
    if recorded_badly and fixed_later:
        return "later", None
    if files.is_dir(path):
        return "ok", None

    there = files.exists(path)
    if not there and retired_later and (out.get("dir") or files.in_history(recorded_at, out.get("sha256"))):
        return "later", None
    if not there:
        return "missing", f"missing: {out['path']} -> {path}"
    if not out.get("sha256"):
        return "missing", f"recorded without a hash: {out['path']}"
    if files.sha256(path) == out["sha256"]:
        return "ok", None
    if rewritten_later:
        return "later", None
    if files.in_history(recorded_at, out["sha256"]):
        return "later", None
    return "changed", f"changed since recorded, and the recorded version is not in git: {out['path']}"


def clocks(clock: dict, ticket_id: Optional[str], now: float) -> dict:
    """The two wall clocks of a session, in minutes: with setup (since the pod started being set up) and without
    (ticket to verdict: since the round started). A round still running is measured to now."""
    this_round = (clock.get("rounds") or {}).get(ticket_id, {}) if ticket_id else {}
    end = this_round.get("round_end") or clock.get("end") or now

    def minutes_since(start: Optional[float]) -> Optional[float]:
        return round((end - start) / 60, 1) if start is not None else None

    return {"with_setup_min": minutes_since(clock.get("setup_start")),
            "without_setup_min": minutes_since(this_round.get("round_start"))}
