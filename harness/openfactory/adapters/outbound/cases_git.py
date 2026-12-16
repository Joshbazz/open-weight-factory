"""The Cases port over git: the investigation cases as the operations repo holds them on its main branch, read
without checking anything out, and the commit a writer may read for each."""
from __future__ import annotations

import subprocess
from pathlib import Path

from ...domain.spec_cases import SpecCase, case_from

CASES = "evals/investigations"          # the folder of the repo the cases are in, unless told another


class GitCases:
    def __init__(self, repo: Path, ref: str = "origin/main", folder: str = CASES):
        self.repo, self.ref, self.folder = Path(repo), ref, folder.strip("/")

    def names(self) -> list[str]:
        listed = self._git("ls-tree", "-r", "--name-only", self.ref, "--", self.folder).split()
        return sorted(name.split("/")[-2] for name in listed if name.endswith("/case.md"))

    def case(self, folder: str) -> SpecCase:
        return case_from(folder, self._git("show", f"{self.ref}:{self.folder}/{folder}/case.md"))

    def commit_before(self, case: SpecCase) -> str:
        """The last commit on the branch from before the case's day began (Eastern): the code as it stood when
        the question was asked, with neither the case nor any fix it led to in it."""
        found = self._git("rev-list", "-1", f"--before={case.date}T00:00:00-05:00", self.ref).strip()
        if not found:
            raise ValueError(f"the repo has no commit from before {case.date}")
        return found

    def _git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=True).stdout
