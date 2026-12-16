"""What a ticket asks for and what a change is, in numbers: how scattered, how big, what it touches, what the
files' past looks like, what the ticket's own text is like. Pure: text and plain records in, plain records out.

Kept at the finest grain there is (one entry per file) with the totals beside it, so any other total can be made
later without going back to the diff. The measures are the ones the literature finds to matter, named there:

    scatter     files, directories, apps, hunks, and how evenly the change is spread over its files (entropy).
                Change-level defect prediction calls this group "diffusion"; for coding agents it is the strongest
                single predictor of failure, stronger than size.
    size        lines added and deleted, split by what kind of file they are in
    critical    files matching the paths the lab has named as critical
    history     how often these files changed before the ticket's base, by how many people, how many of those
                changes were fixes, how big the files are, and which files usually change with them
    text        the ticket's own length and how many acceptance criteria and holdout checks it has

Two bands are borrowed, not fitted here: SWE-bench-Live reports agent success under 10% once a patch touches three
or more files or more than a hundred lines, and none solved at seven files or more. This lab has too few tickets to
fit bands of its own.
"""
from __future__ import annotations

import hashlib
import math
import re
from fnmatch import fnmatch
from typing import Optional

KINDS = ("source", "tests", "docs", "config")
CONFIG_SUFFIXES = (".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".env", ".service", ".timer", ".sql", ".lock")
FILES_BANDS = ((1, "1 file"), (2, "2 files"), (6, "3 to 6 files"), (None, "7 files or more"))
LINES_BANDS = ((10, "up to 10 lines"), (100, "11 to 100 lines"), (None, "over 100 lines"))


# ------------------------------------------------------------------------------------------------- one change


def files_of(diff: str) -> list[dict]:
    """A unified diff, one entry per file: its path, lines added and deleted, hunks, and what happened to it
    (modified, new, deleted, renamed), in the diff's own order."""
    files, current = [], None
    for line in diff.splitlines():
        opened = re.match(r"diff --git a/(.+?) b/(.+)$", line)
        if opened:
            current = {"path": opened.group(2), "added": 0, "deleted": 0, "hunks": 0, "status": "modified",
                       "binary": False}
            files.append(current)
        elif current is None:
            continue
        elif line.startswith("new file mode"):
            current["status"] = "new"
        elif line.startswith("deleted file mode"):
            current["status"] = "deleted"
        elif line.startswith("rename from "):
            current["status"] = "renamed"
        elif line.startswith(("Binary files ", "GIT binary patch")):
            current["binary"] = True
        elif line.startswith("@@"):
            current["hunks"] += 1
        elif line.startswith("+") and not line.startswith("+++"):
            current["added"] += 1
        elif line.startswith("-") and not line.startswith("---"):
            current["deleted"] += 1
    return files


def kind_of(path: str) -> str:
    """What a file is for, by where it is and what it is called."""
    name = path.rsplit("/", 1)[-1]
    in_tests = "/tests/" in f"/{path}" or name.startswith("test_") or name.endswith("_test.py")
    if in_tests or name == "conftest.py":
        return "tests"
    if path.startswith("docs/") or name.endswith((".md", ".rst", ".txt")):
        return "docs"
    if name.endswith(CONFIG_SUFFIXES) or "/deploy/" in f"/{path}":
        return "config"
    return "source"


def app_of(path: str) -> str:
    """The part of the repo a file belongs to: apps/<name> for a file under apps/, else its top folder."""
    pieces = path.split("/")
    if pieces[0] == "apps" and len(pieces) > 2:
        return "/".join(pieces[:2])
    return pieces[0] if len(pieces) > 1 else "(root)"


def change_profile(diff: str, critical: tuple[str, ...] = ()) -> dict:
    """Everything counted about one change. `files` is the grain; the rest are totals of it."""
    files = files_of(diff)
    for file in files:
        file.update(kind=kind_of(file["path"]), app=app_of(file["path"]), lines=file["added"] + file["deleted"],
                    critical=is_critical(file["path"], critical))
    lines = [file["lines"] for file in files]
    total = sum(lines)
    of_kind = lambda kind: [file for file in files if file["kind"] == kind]
    counted = {"files": len(files),
               "dirs": len({file["path"].rsplit("/", 1)[0] if "/" in file["path"] else "" for file in files}),
               "apps": len({file["app"] for file in files}),
               "hunks": sum(file["hunks"] for file in files),
               "lines_added": sum(file["added"] for file in files),
               "lines_deleted": sum(file["deleted"] for file in files),
               "lines_changed": total,
               "files_new": sum(file["status"] == "new" for file in files),
               "files_deleted": sum(file["status"] == "deleted" for file in files),
               "files_renamed": sum(file["status"] == "renamed" for file in files),
               "files_binary": sum(file["binary"] for file in files),
               "entropy": entropy(lines),
               "largest_file_share": round(max(lines) / total, 3) if total else None,
               "hunks_per_file": round(sum(file["hunks"] for file in files) / len(files), 2) if files else None,
               "critical": sum(file["critical"] for file in files),
               "critical_files": [file["path"] for file in files if file["critical"]]}
    for kind in KINDS:
        counted[f"files_{kind}"] = len(of_kind(kind))
        counted[f"lines_{kind}"] = sum(file["lines"] for file in of_kind(kind))
    counted["composite"] = round(counted["files"] + counted["hunks"] + total / 10, 1)
    counted["files_band"] = band(counted["files"], FILES_BANDS) if files else None
    counted["lines_band"] = band(total, LINES_BANDS) if files else None
    return {**counted, "file_list": files}


def is_critical(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch(path, pattern) for pattern in patterns)


def entropy(lines_per_file: list[int]) -> Optional[float]:
    """How evenly a change is spread over its files, 0 to 1: 0 when it is all in one file, 1 when every file got
    the same share. (Shannon entropy of the shares, over the most it could be for that many files.)"""
    total, several = sum(lines_per_file), [n for n in lines_per_file if n]
    if not total:
        return None
    if len(several) < 2:
        return 0.0
    spread = -sum(n / total * math.log2(n / total) for n in several)
    return round(spread / math.log2(len(several)), 3)


def band(count: int, bands: tuple) -> str:
    return next(name for limit, name in bands if limit is None or count <= limit)


# ------------------------------------------------------------------------------------------------- the ticket


def text_profile(text: str, holdouts: int = 0) -> dict:
    """The ticket as written, in markdown or in an issue tracker's wiki markup (the factory's tickets are in the second:
    `*Heading:*`, `# item`, `{{code}}`). Criteria are the items, numbered or bulleted, at the first level under
    an "Acceptance Criteria:" heading; a ticket with no such heading has none counted."""
    after = re.split(r"acceptance criteria:?\**", text, maxsplit=1, flags=re.I)
    criteria = 0
    for line in (after[1].splitlines() if len(after) > 1 else []):
        if re.match(r" {0,3}(\d+[.)]|[*#-])\s", line):
            criteria += 1
        elif criteria and re.match(r"\s*\*{1,2}\w[^*\n]*:\*{1,2}", line):
            break                                       # the next bold heading ends the list
    code = re.findall(r"`([^`\n]+)`|\{\{([^}\n]+)\}\}", text)
    spans = [one or other for one, other in code]
    named = {span for span in spans if re.fullmatch(r"[\w./-]+\.(?:py|md|json|sql|sh|toml|ya?ml|service|timer)", span)}
    return {"sha": hashlib.sha256(text.encode()).hexdigest()[:16],          # as a round's env.json keeps it
            "chars": len(text), "words": len(text.split()), "lines": text.count("\n") + 1,
            "criteria": criteria, "holdouts": holdouts, "files_named": len(named),
            "code_spans": len(spans)}


def plan_profile(plan: dict, reference_files: Optional[list[str]] = None,
                 existing_source: Optional[list[str]] = None) -> dict:
    """What a plan says about the work before any of it is done, and (given the files the reference change really
    touched) how well it foresaw them. `existing_source` is the reference change's source and config files that
    were already there at the base: the ones a plan can be held to. A new file can fairly be given another name
    (most "missed" files are tests the planner named differently), so `source_recall` counts only those."""
    parts = plan.get("shards", [])
    owned = [file for part in parts for file in part.get("write_files", [])]
    told = {"parts": len(parts), "files": len(owned),
            "files_per_part": {part["id"]: len(part.get("write_files", [])) for part in parts},
            "constraints": sum(len(part.get("constraints", [])) for part in parts),
            "provides": sum(len(part.get("provides", [])) for part in parts),
            "planned_by": (plan.get("planned_by") or {}).get("planner")}
    if reference_files is not None:
        told.update(foreseen(owned, reference_files))
    if existing_source is not None:
        told["source_recall"] = foreseen(owned, existing_source)["file_recall"]
        told["source_missed"] = sorted(set(existing_source) - set(owned))
    return told


def foreseen(expected: list[str], actual: list[str]) -> dict:
    """How well one list of files foresaw another: of the files really touched, the share expected (recall), and
    of those expected, the share really touched (precision)."""
    both = set(expected) & set(actual)
    return {"file_recall": round(len(both) / len(set(actual)), 3) if actual else None,
            "file_precision": round(len(both) / len(set(expected)), 3) if expected else None}


def history_profile(by_file: dict[str, dict]) -> dict:
    """The past of a change's files, as of the ticket's base. `by_file` has, for each file that existed: commits,
    authors (a list), fixes, days_since_last, lines_at_base, usually_with (files that changed in at least half of
    its commits). `files` is the grain; the rest are totals."""
    known = [past for past in by_file.values() if past.get("commits")]
    authors = {author for past in known for author in past.get("authors", [])}
    alongside = {other for past in known for other in past.get("usually_with", [])} - set(by_file)
    return {"files_with_history": len(known),
            "files_without_history": len(by_file) - len(known),
            "commits": sum(past["commits"] for past in known),
            "commits_most": max((past["commits"] for past in known), default=0),
            "authors": len(authors),
            "fixes": sum(past.get("fixes") or 0 for past in known),
            "days_since_last_least": min((past["days_since_last"] for past in known), default=None),
            "lines_at_base": sum(past.get("lines_at_base") or 0 for past in by_file.values()),
            "usually_with_missing": sorted(alongside),
            "files": by_file}
