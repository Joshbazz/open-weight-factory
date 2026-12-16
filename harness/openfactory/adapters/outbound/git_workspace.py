"""Workspace on git: a detached worktree of the repo at the ticket's base, under the run's work folder."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Optional, Sequence

from ...domain.records import Change, Ticket, Tidying
from ...domain.repos import files_by_repo, join_diffs, owner, split_diff
from .source_folder import SourceFolder

JUNK_SUFFIXES = (".probe", ".orig", ".rej", ".bak", ".tmp", ".log", ".db", ".sqlite", ".sqlite3", ".pyc", ".swp")
# An added line of a diff that carries a debugging leftover.
DEBUG_LINE = re.compile(r"^\+(?!\+\+).*("
                        r"\bPROBE\b|\bbreakpoint\(\)|\bimport pdb\b|\bpdb\.set_trace\(|"
                        r"print\(\s*[\"']\s*(DEBUG|debug|XXX)\b)")


class GitWorkspace:
    def __init__(self, repo: Path, work: Path):
        self.repo = Path(repo)          # the primary checkout. It is only read, and never switched.
        self.work = Path(work)          # where worktrees go: <run>/work
        self.tree = self.work / self.repo.name

    def read_at_base(self, ticket: Ticket, path: str) -> Optional[str]:
        shown = self._git(self.repo, "show", f"{ticket.base}:{path}")
        return None if shown.returncode else shown.stdout

    # the joined code, for the review's quote check and the fit checks
    def read(self, path: str) -> Optional[str]:
        return SourceFolder(self.tree).read(path)

    def is_file(self, path: str) -> bool:
        return SourceFolder(self.tree).is_file(path)

    def find(self, pattern: str) -> list[str]:
        return SourceFolder(self.tree).find(pattern)

    def join(self, ticket: Ticket, diffs: dict[str, str]) -> tuple[Change, dict[str, str]]:
        """Parts own disjoint files, so the order does not matter; they go in by part id."""
        self.close()
        self.work.mkdir(parents=True, exist_ok=True)
        self._git(self.repo, "worktree", "add", "--detach", "-q", str(self.tree), ticket.base, check=True)
        applied = {part: self._apply(diffs[part]) for part in sorted(diffs)}
        return Change(revision=1, diff=self._whole_diff(ticket.base)), applied

    def factory_diff(self, ticket: Ticket) -> str:
        if not ticket.factory_head:
            raise ValueError(f"{ticket.id} has no factory change on record (no pr_head in the manifest)")
        return self._git(self.repo, "diff", "--binary", ticket.base, ticket.factory_head, check=True).stdout

    def replace(self, ticket: Ticket, diff: str, revision: int) -> Change:
        self.close()
        self.work.mkdir(parents=True, exist_ok=True)
        self._git(self.repo, "worktree", "add", "--detach", "-q", str(self.tree), ticket.base, check=True)
        if diff.strip():
            self._git(self.tree, "apply", "--binary", "-", stdin=diff, check=True)
        return Change(revision, self._whole_diff(ticket.base))

    def tidy(self, ticket: Ticket, change: Change, planned: Sequence[str]) -> tuple[Change, Tidying]:
        """A file goes only when the change ADDS it, no plan lists it, and it is binary or has a junk suffix
        (S21's change carried a debug copy, `rate_cap.py.probe`; S22's a 1.6 MB SQLite file). Debug lines added
        to source are listed and left: taking a line out is an edit, and edits are a builder's."""
        self._git(self.tree, "add", "-A", check=True)
        added = self._git(self.tree, "diff", "--cached", "--name-status", ticket.base, check=True).stdout.splitlines()
        counts = self._git(self.tree, "diff", "--cached", "--numstat", ticket.base, check=True).stdout.splitlines()
        staged = self._git(self.tree, "diff", "--cached", ticket.base, check=True).stdout
        self._git(self.tree, "reset", "-q", check=True)
        binary = {row.split("\t")[2] for row in counts if row.count("\t") >= 2 and row.split("\t")[0] == "-"}
        removed = []
        for row in added:
            status, _, path = row.partition("\t")
            f = self.tree / path
            if not status.startswith("A") or path in planned or not f.is_file():
                continue
            why = None
            if path.lower().endswith(JUNK_SUFFIXES):
                why = "junk suffix"
            elif path in binary:
                why = "binary file" + (" (SQLite database)" if f.read_bytes()[:15] == b"SQLite format 3" else "")
            if why:
                removed.append({"file": path, "why": why, "bytes": f.stat().st_size})
                f.unlink()
        gone = {x["file"] for x in removed}
        is_source = lambda file: bool(file) and file.endswith(".py") and "/tests/" not in file
        debug, current = [], None
        for line in staged.splitlines():
            if line.startswith("+++ b/"):
                current = line[6:]
            elif is_source(current) and current not in gone and DEBUG_LINE.search(line):
                debug.append({"file": current, "line": line[1:].strip()[:160]})
        if removed:
            change = Change(change.revision, self._whole_diff(ticket.base))
        return change, Tidying(tuple(removed), tuple(debug[:20]))

    def close(self) -> None:
        if self.tree.exists():
            self._git(self.repo, "worktree", "remove", "--force", str(self.tree))

    def _apply(self, diff: str) -> str:
        if not diff.strip():
            return "empty"
        if self._git(self.tree, "apply", "--binary", "-", stdin=diff).returncode == 0:
            return "applied"
        three_way = self._git(self.tree, "apply", "--3way", "--binary", "-", stdin=diff)
        return "applied-3way" if three_way.returncode == 0 else "conflict"

    def _whole_diff(self, base: str) -> str:
        self._git(self.tree, "add", "-A", "-N", check=True)      # so new files show in the diff
        diff = self._git(self.tree, "diff", "--binary", base, check=True).stdout
        self._git(self.tree, "reset", "-q", check=True)
        return diff

    @staticmethod
    def _git(where: Path, *args: str, stdin: Optional[str] = None, check: bool = False):
        return subprocess.run(["git", "-C", str(where), *args], input=stdin, text=True, capture_output=True,
                              check=check)


class ReposWorkspace:
    """The workspace of a ticket that writes several repos (12-01): one GitWorkspace per repo, each tree at
    <work>/<repo>, so a path read from <work> is the prefixed path the change uses. Same calls as GitWorkspace.
    `checkouts` is {repo: its primary checkout on this machine}."""

    def __init__(self, checkouts: dict[str, Path], work: Path):
        self.work = Path(work)
        self.each = {repo: GitWorkspace(Path(path), self.work) for repo, path in checkouts.items()}
        self.repo = next(iter(self.each.values())).repo         # the primary checkout, as GitWorkspace names it

    def read_at_base(self, ticket: Ticket, path: str) -> Optional[str]:
        repo = owner(path, list(self.each))
        return self.each[repo].read_at_base(ticket.only(repo), path[len(repo) + 1:])

    def read(self, path: str) -> Optional[str]:
        return SourceFolder(self.work).read(path)

    def is_file(self, path: str) -> bool:
        return SourceFolder(self.work).is_file(path)

    def find(self, pattern: str) -> list[str]:
        return SourceFolder(self.work).find(pattern)

    def join(self, ticket: Ticket, diffs: dict[str, str]) -> tuple[Change, dict[str, str]]:
        split = {part: split_diff(diff, self.each) for part, diff in diffs.items()}
        applied: dict[str, list[str]] = {part: [] for part in diffs}
        for repo, workspace in self.each.items():
            _, said = workspace.join(ticket.only(repo), {part: split[part][repo] for part in diffs})
            for part, how in said.items():
                if how != "empty":
                    applied[part].append(how)
        worst = lambda hows: ("conflict" if "conflict" in hows else "applied-3way" if "applied-3way" in hows
                              else "applied" if hows else "empty")
        return Change(revision=1, diff=self._whole(ticket)), {part: worst(hows) for part, hows in applied.items()}

    def factory_diff(self, ticket: Ticket) -> str:
        return join_diffs({repo: workspace.factory_diff(ticket.only(repo)) if ticket.at(repo).factory_head else ""
                           for repo, workspace in self.each.items()})

    def replace(self, ticket: Ticket, diff: str, revision: int) -> Change:
        split = split_diff(diff, self.each)
        for repo, workspace in self.each.items():
            workspace.replace(ticket.only(repo), split[repo], revision)
        return Change(revision, self._whole(ticket))

    def tidy(self, ticket: Ticket, change: Change, planned: Sequence[str]) -> tuple[Change, Tidying]:
        planned_in = files_by_repo([p for p in planned if p.split("/", 1)[0] in self.each], self.each)
        removed, debug = [], []
        for repo, workspace in self.each.items():
            _, said = workspace.tidy(ticket.only(repo), change, planned_in[repo])
            removed += [{**x, "file": f"{repo}/{x['file']}"} for x in said.removed]
            debug += [{**x, "file": f"{repo}/{x['file']}"} for x in said.debug_lines]
        if removed:
            change = Change(change.revision, self._whole(ticket))
        return change, Tidying(tuple(removed), tuple(debug[:20]))

    def close(self) -> None:
        for workspace in self.each.values():
            workspace.close()

    def _whole(self, ticket: Ticket) -> str:
        return join_diffs({repo: workspace._whole_diff(ticket.at(repo).base) for repo, workspace in self.each.items()})


class TicketWorkspaces:
    """The workspace each ticket needs, made when first asked for: profiling walks many tickets, some of several
    repos (12-01). Only what profiling reads goes through it."""

    def __init__(self, make):
        self.make, self.made = make, {}     # make(ticket) -> a GitWorkspace or a ReposWorkspace

    def _for(self, ticket):
        if ticket.id not in self.made:
            self.made[ticket.id] = self.make(ticket)
        return self.made[ticket.id]

    def factory_diff(self, ticket) -> str:
        return self._for(ticket).factory_diff(ticket)

    def read_at_base(self, ticket, path: str):
        return self._for(ticket).read_at_base(ticket, path)
