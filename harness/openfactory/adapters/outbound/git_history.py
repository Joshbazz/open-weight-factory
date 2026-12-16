"""The History port over git: what happened to a set of files before a ticket's base commit.

Everything is read as of the base, never after it: a profile must not know what the ticket's own change did.
One `git log` per call, over the year before the base, listing every file each commit touched (so that the files
that usually change together can be seen).
"""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path
from typing import Callable

from ...domain.repos import files_by_repo

FIX_WORDS = re.compile(r"\b(fix(es|ed)?|bug|hotfix|regression|revert)\b", re.I)
SEPARATOR = "\x1e"
DAY = 86400


class GitHistory:
    def __init__(self, repo: Path, days: int = 365):
        self.repo, self.days = Path(repo), days

    def history(self, ticket, files: list[str]) -> dict[str, dict]:
        """For each file: commits, authors, fixes, days_since_last, lines_at_base, usually_with. A file that did
        not exist at the base has zero commits and zero lines."""
        base_time = int(self._git("show", "-s", "--format=%ct", ticket.base).strip() or 0)
        commits = self.commits(ticket.base, files, since=base_time - self.days * DAY)
        told = {}
        for file in files:
            mine = [commit for commit in commits if file in commit["files"]]
            together = {}
            for commit in mine:
                for other in commit["files"] - {file}:
                    together[other] = together.get(other, 0) + 1
            usually = sorted(other for other, times in together.items() if len(mine) >= 3 and times * 2 >= len(mine))
            told[file] = {"commits": len(mine),
                          "authors": sorted({commit["author"] for commit in mine}),
                          "fixes": sum(bool(FIX_WORDS.search(commit["subject"])) for commit in mine),
                          "days_since_last": round((base_time - mine[0]["time"]) / DAY, 1) if mine else None,
                          "lines_at_base": self.lines_at(ticket.base, file),
                          "usually_with": usually}
        return told

    def commits(self, base: str, files: list[str], since: int) -> list[dict]:
        """The commits reachable from the base that touched any of the files, newest first, each with every file
        it touched. Authors are kept as a short hash of their email: who is counted, not named."""
        if not files:
            return []
        said = self._git("log", base, f"--since={since}", "--full-diff", "--name-only",
                         f"--format={SEPARATOR}%ct|%ae|%s", "--", *files)
        found = []
        for block in said.split(SEPARATOR)[1:]:
            head, *names = block.strip().splitlines()
            time, author, subject = head.split("|", 2)
            who = hashlib.sha256(author.encode()).hexdigest()[:8]
            found.append({"time": int(time), "author": who, "subject": subject,
                          "files": {name for name in names if name.strip()}})
        return found

    def lines_at(self, base: str, file: str) -> int:
        shown = subprocess.run(["git", "-C", str(self.repo), "show", f"{base}:{file}"], capture_output=True)
        return shown.stdout.count(b"\n") if shown.returncode == 0 else 0

    def _git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=True).stdout


class ReposHistory:
    """History for any ticket: one repo's GitHistory, or for a ticket of several repos each repo's own, its files
    named with the repo in front as in the ticket's change (12-01)."""

    def __init__(self, of: Callable[[str], GitHistory]):
        self.of = of                        # repo name -> its GitHistory

    def history(self, ticket, files: list[str]) -> dict[str, dict]:
        if not ticket.multi:
            return self.of(ticket.repo).history(ticket, files)
        told = {}
        for repo, mine in files_by_repo(files, [r.repo for r in ticket.repos]).items():
            for file, said in (self.of(repo).history(ticket.only(repo), mine) if mine else {}).items():
                told[f"{repo}/{file}"] = {**said, "usually_with": [f"{repo}/{other}" for other in said["usually_with"]]}
        return told
