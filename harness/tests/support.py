"""What the tests share: where things are, the saved runs, a repo to build in, and two small fakes.

Saved runs and the repo come from one of two places.

  the fixtures (the default)   tests/fixtures/: three real rounds, two controls and two reviewer cases, trimmed to
                               the files a replay reads, and the few source files those rounds touched. They are in
                               this repo, so these tests run on any machine and are never skipped.
  the archive (on purpose)     OPENFACTORY_ARCHIVE=<folder of saved runs>: every round the old harness saved, with
                               the real first-repo checkout (LAB_REPO). A missing folder is an error.
"""
from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path

from openfactory.adapters.outbound.git_workspace import GitWorkspace
from openfactory.adapters.outbound.prompt_files import load_prompts
from openfactory.adapters.outbound.replay import MemoryNotes
from openfactory.adapters.outbound.tickets_folder import TicketsFolder
from openfactory.application.job import Job, Ports
from openfactory.bootstrap import Places
from openfactory.domain.records import Ticket
from openfactory.settings import RoundSettings

TESTS = Path(__file__).resolve().parent
HARNESS = TESTS.parent
ROOT = HARNESS.parent
FIXTURES = TESTS / "fixtures"
RECORDS = ROOT / "runs" / "records"

P = load_prompts()
TICKETS = TicketsFolder(ROOT / "tickets")

ARCHIVE = os.environ.get("OPENFACTORY_ARCHIVE")
if ARCHIVE:
    RUNS = Path(ARCHIVE).expanduser().resolve()
    REPO = Places().repo
    for needed in (RUNS, REPO):
        if not needed.exists():
            raise FileNotFoundError(f"OPENFACTORY_ARCHIVE is set, and {needed} is not there")
else:
    RUNS = FIXTURES / "runs"
    REPO = None                 # made on first use by fixture_repo()

# The runs a replay is checked against are the ones the old harness made (S29 to S39): what they recorded is the
# reference. A run made by this code (it writes `harness_version` into env.json) is not evidence about itself.
SAVED = sorted(p.parent.parent for p in RUNS.glob("*/D-*/out/ready.json")
               if "harness_version" not in json.loads((p.parent / "env.json").read_text()))
WITH_A_RETRY = [run for run in SAVED if (run / "out" / "meta-2.json").exists()]
# the factory's own change, checked and judged (S37)
CONTROLS = [c for c in (RUNS / "T-1322" / "K-factory", RUNS / "T-1216" / "K-fac", RUNS / "T-1319" / "K-fac", RUNS / "T-1346" / "K-fac") if c.exists()]
REVIEWER_CASES = sorted(RUNS.glob("T-1322/X-*"))  # golden-set cases in front of the reviewers (S38)

# The two outcomes were renamed PASS and FAIL on 2026-11-23. Runs before that carry the earlier wording.
OLD_LABELS = {"ready for a human: merge": "PASS: ready to merge", "needs a person (draft PR)": "FAIL: needs a person (draft PR)"}


def run_name(run: Path) -> str:
    """T-1322/D-3 -> "t-1322-d3", the prefix of every session id in that round."""
    return f"{run.parent.name}-{run.name.replace('-', '')}".lower()


def as_saved(gate: dict) -> dict:
    """A gate record without the name of the suite report it read: the old harness did not write that."""
    return {k: ({a: b for a, b in v.items() if a != "junit"} if k in ("before", "after") and isinstance(v, dict) else v) for k, v in gate.items()}


def a_job(ticket, plan, name, pod=None, tests=None, repo=None, notes=None, judge=None, with_ci=True) -> Job:
    """A job for one stage on its own: only the ports that stage will use need be given."""
    return Job(ticket, plan, Ports(pod, tests, judge, repo, None, notes or MemoryNotes(), P), RoundSettings(ci_at_gate=with_ci), name)


# ---------------------------------------------------------------------------------------------------------------------
# A repo to build in
# ---------------------------------------------------------------------------------------------------------------------
_fixture_repo: dict = {}


def fixture_repo() -> tuple[Path, dict[str, str]]:
    """A small git repo named first-repo, made once per test run from tests/fixtures/base/<ticket>/: one
    commit holding the files that ticket's saved rounds read or changed, as they were at the ticket's base, and
    (where a control needs it) a second commit with the factory's own change on top. Returns the repo and a map
    from each real commit id to the commit that stands in for it."""
    if not _fixture_repo:
        home = Path(tempfile.mkdtemp(prefix="openfactory-fixture-repo-"))
        atexit.register(shutil.rmtree, home, ignore_errors=True)
        repo, stands_in = home / "first-repo", {}
        repo.mkdir()
        git = lambda *a, **kw: subprocess.run(["git", "-C", str(repo), "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", *a],
                                              check=True, capture_output=True, text=True, **kw).stdout.strip()
        git("init", "-q")
        git("config", "core.abbrev", "8")       # the real repo is big enough that git writes eight; every saved diff has eight
        for folder in sorted((FIXTURES / "base").iterdir()):
            ticket = TICKETS.ticket(folder.name)
            git("checkout", "-q", "--orphan", f"base-{ticket.id}")
            git("rm", "-rqf", "--ignore-unmatch", ".")
            shutil.copytree(folder / "files", repo, dirs_exist_ok=True)
            git("add", "-A")
            git("commit", "-q", "-m", f"{ticket.id}: the files its saved rounds touched, at its base")
            stands_in[ticket.base] = git("rev-parse", "HEAD")
            if (folder / "factory.diff").exists():
                git("apply", "--binary", "-", input=(folder / "factory.diff").read_text())
                git("add", "-A")
                git("commit", "-q", "-m", f"{ticket.id}: the factory's own change")
                stands_in[ticket.factory_head] = git("rev-parse", "HEAD")
        _fixture_repo.update(repo=repo, stands_in=stands_in)
    return _fixture_repo["repo"], _fixture_repo["stands_in"]


def at_fixture(ticket: Ticket) -> Ticket:
    """The ticket with its commits swapped for the fixture repo's (the archive's repo has the real ones)."""
    if ARCHIVE:
        return ticket
    _, stands_in = fixture_repo()
    return replace(ticket, base=stands_in[ticket.base], factory_head=stands_in.get(ticket.factory_head, ""))


def repo_path() -> Path:
    return REPO if ARCHIVE else fixture_repo()[0]


class FixtureWorkspace(GitWorkspace):
    """GitWorkspace, unchanged, over the fixture repo. A test hands it the real ticket (so every packet and record
    names the real base); each call that reaches git is given the commit that stands in for it."""

    def read_at_base(self, ticket, path):
        return super().read_at_base(at_fixture(ticket), path)

    def join(self, ticket, diffs):
        return super().join(at_fixture(ticket), diffs)

    def replace(self, ticket, diff, revision):
        return super().replace(at_fixture(ticket), diff, revision)

    def tidy(self, ticket, change, planned):
        return super().tidy(at_fixture(ticket), change, planned)

    def factory_diff(self, ticket):
        return super().factory_diff(at_fixture(ticket))


def workspace(work: Path) -> GitWorkspace:
    """The Workspace adapter a round uses, with its worktrees under `work`."""
    return GitWorkspace(REPO, work) if ARCHIVE else FixtureWorkspace(fixture_repo()[0], work)


# ---------------------------------------------------------------------------------------------------------------------
# A pod that records what it is told
# ---------------------------------------------------------------------------------------------------------------------
class FakePod:
    """Stands where ssh and scp to a pod would. It records every command, says every session asked about is done,
    and (given a saved run) answers a pull of a session's out/ folder with the saved one."""

    ip, port = "10.0.0.1", 22

    def __init__(self, run: Path = None, answers=()):
        self.calls, self.outs, self.answers = [], {}, list(answers)     # answers: (text in the command, what the pod says)
        for meta in (run.glob("parts/*/packet/meta.json") if run else ()):
            self.outs[json.loads(meta.read_text())["id"]] = meta.parent.parent / "out"

    def run(self, command, check=True, timeout=300):
        self.calls.append(("run", command))
        for i, (text, said) in enumerate(self.answers):
            if text in command:
                if isinstance(said, list):                  # a list is said one item per call
                    said = said.pop(0) if len(said) > 1 else said[0]
                return subprocess.CompletedProcess(command, 0, stdout=said, stderr="")
        done = "\n".join(f"DONE {i}" for i in re.findall(r"echo DONE (\S+)", command))
        return subprocess.CompletedProcess(command, 0, stdout=done or "RC=0\n", stderr="")

    def start(self, command):
        self.calls.append(("start", command))

    def push(self, src, dest):
        self.calls.append(("push", Path(src).name, dest))

    def pull(self, src, dest):
        self.calls.append(("pull", src, Path(dest).name))
        session = re.search(r"/runs/([^/]+)/out$", src)
        if session:
            shutil.copytree(self.outs[session.group(1)], dest)
