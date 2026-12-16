"""The Checker for a ticket that writes several repos (12-01).

Each repo's part of the change goes to that repo's own one-repo checker, and the answers are put together:

    suite       every repo the change touches that has a suite (a repo of migrations has none: they are checked by
                the factory's gates in the judge's call). A failure is named "<repo>: <test>".
    own check   the ticket's Verification line, in the first repo, as for a one-repo ticket.
    CI          each touched repo's own CI: the first repo's jobs (ci_local / ci_pod), and for an agent repo its
                workflow's lint step, `ruff check .` (RuffCi). Its tests are the suite above, run with the same
                install, so they are not run twice.

The first repo's junit stands for the suite's report; `reports` keeps every repo's, for the judge.
"""
from __future__ import annotations

import collections
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from ...domain.records import Change, CheckResult, CiRun, OwnCheck, SuiteRun, TestList, Ticket
from ...domain.repos import split_diff


class ReposChecker:
    def __init__(self, checkers: dict, cis: dict):
        self.checkers = checkers                # {repo: a one-repo Suites}, the first repo first
        self.cis = cis                          # {repo: its CI, or None when it has none here}
        self.first = next(iter(checkers))

    def _parts(self, ticket: Ticket, change: Change) -> dict[str, Change]:
        split = split_diff(change.diff, self.checkers)
        return {repo: Change(change.revision, diff) for repo, diff in split.items() if diff.strip()}

    def suite(self, ticket: Ticket, change: Change) -> SuiteRun:
        runs = {repo: self.checkers[repo].suite(ticket.only(repo), part)
                for repo, part in self._parts(ticket, change).items() if ticket.at(repo).suite}
        if not runs:
            return SuiteRun(tests_run=0, new_failures=())
        junit = (runs.get(self.first) or next(iter(runs.values()))).junit
        return SuiteRun(tests_run=sum(r.tests_run for r in runs.values()),
                        new_failures=tuple(f"{repo}: {test}" for repo, r in runs.items() for test in r.new_failures),
                        crashed=any(r.crashed for r in runs.values()),
                        seconds=round(sum(r.seconds for r in runs.values()), 1), junit=junit,
                        reports=tuple((repo, r.junit) for repo, r in runs.items()))

    def own_check(self, ticket: Ticket, change: Change) -> Optional[OwnCheck]:
        part = self._parts(ticket, change).get(self.first, Change(change.revision, ""))
        return self.checkers[self.first].own_check(ticket.only(self.first), part)

    def ci(self, ticket: Ticket, change: Change) -> CiRun:
        runs = {repo: self.cis[repo].ci(ticket.only(repo), part)
                for repo, part in self._parts(ticket, change).items() if self.cis.get(repo)}
        many = len(runs) > 1
        name = lambda repo, job: f"{repo} {job}" if many else job
        return CiRun(green=all(r.green for r in runs.values()),
                     jobs={name(repo, job): said for repo, r in runs.items() for job, said in r.jobs.items()},
                     new_failures=tuple(failure for r in runs.values() for failure in r.new_failures),
                     log="\n".join(r.log for r in runs.values() if r.log))

    def test_list(self, check: CheckResult) -> TestList:
        return self.checkers[self.first].test_list(check)

    def pod_matches_docker(self, ticket: Ticket) -> bool:
        return self.checkers[ticket.repo].pod_matches_docker(ticket.only(ticket.repo))

    def preflight(self, ticket: Ticket) -> None:
        for r in ticket.repos:
            if r.suite:
                self.checkers[r.repo].preflight(ticket.only(r.repo))

    def base_suite(self, ticket: Ticket) -> dict:
        """For the judge, one repo at a time: `ticket` is a one-repo view (Ticket.only)."""
        return self.checkers[ticket.repo].base_suite(ticket)


# ruff --output-format concise: "path:line:col: RULE [*] message", the [*] only when ruff can fix it itself.
RUFF_LINE = re.compile(r"^(?P<path>[^:\s]+):\d+:\d+: (?P<rule>[A-Z]+\d+) (?:\[\*\] )?(?P<message>.*)$")


class RuffCi:
    """An agent repo's pull-request CI, as far as it is not the suite: `ruff check .` with the repo's own ruff
    settings and its dev extra's ruff, in python:3.11 (the workflow's). A finding that is also on the base, same
    file, rule and message, is the base's and not the change's. Kept per diff, like LocalCi."""

    def __init__(self, cache: Path, checkout: Path, runs: Path, image: str = "python:3.11"):
        self.cache, self.checkout, self.runs, self.image = Path(cache), Path(checkout), Path(runs), image

    def ci(self, ticket: Ticket, change: Change) -> CiRun:
        key = hashlib.sha256(change.diff.encode()).hexdigest()[:12]
        kept = self.cache / f"{ticket.repo}-{key}" / "ci.json"
        if kept.exists():
            saved = json.loads(kept.read_text())
            return CiRun(saved["green"], saved["jobs"], tuple(saved["new_failures"]), saved["log"])
        base = self._findings(ticket, "", self.runs / "base" / ticket.base[:12] / "ruff")
        after = self._findings(ticket, change.diff, kept.parent)
        new = after - base
        failures = tuple(f"[CI ruff] {path} {rule} {message}" for (path, rule, message), n in sorted(new.items())
                         for _ in range(n))
        run = CiRun(green=not failures, jobs={"ruff": "failure" if failures else "success"}, new_failures=failures,
                    log="\n".join(failures[:40]))
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({**run.__dict__, "new_failures": list(run.new_failures)}, indent=1))
        return run

    def _findings(self, ticket: Ticket, diff: str, home: Path) -> collections.Counter:
        """ruff's findings on the base with `diff` applied, as a count of (file, rule, message)."""
        found = home / "ruff.txt"
        if not diff and found.exists():
            return parse_ruff(found.read_text())
        tree = home / "tree"
        shutil.rmtree(tree, ignore_errors=True)
        home.mkdir(parents=True, exist_ok=True)
        git = lambda *args, **more: subprocess.run(["git", *args], capture_output=True, text=True, check=True, **more)
        git("-C", str(self.checkout), "worktree", "add", "--detach", "-q", str(tree), ticket.base)
        try:
            if diff.strip():
                git("-C", str(tree), "apply", "--binary", "-", input=diff)
            ruff = (r"pip install -q --root-user-action=ignore $(python -c 'import tomllib;"
                    r"print(next(d for d in tomllib.load(open(\"pyproject.toml\",\"rb\"))[\"project\"]"
                    r"[\"optional-dependencies\"][\"dev\"] if d.startswith(\"ruff\")))') 2>&1 | tail -2; "
                    "ruff check --output-format concise . ; true")
            ran = subprocess.run(["docker", "run", "--rm", "-v", f"{tree}:/src:ro", "-v", "lab-ci-pip:/root/.cache/pip",
                                  "-w", "/src", self.image, "sh", "-c", "cp -a /src /w && cd /w && " + ruff],
                                 capture_output=True, text=True, timeout=900)
            found.write_text(ran.stdout)
            return parse_ruff(ran.stdout)
        finally:
            subprocess.run(["git", "-C", str(self.checkout), "worktree", "remove", "--force", str(tree)],
                           capture_output=True, text=True)


def parse_ruff(text: str) -> collections.Counter:
    lines = (RUFF_LINE.match(line.strip()) for line in text.splitlines())
    return collections.Counter((m["path"], m["rule"], m["message"]) for m in lines if m)
