"""The judge's review folder for a ticket that writes three repos (12-01): a checkout, a diff and gate facts per repo,
with every repo in the prompt, as the factory's runner lays them out. Two small real git repos stand in for each."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.judge_claude import ClaudeJudge
from openfactory.domain.records import Change, CheckResult, JudgeCase, RepoAt, Ticket
from openfactory.domain.repos import join_diffs

OPS_CHANGE = ("diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1,2 @@\n x = 1\n+y = 2\n")
AGENT_CHANGE = ("diff --git a/scripts/f.py b/scripts/f.py\nnew file mode 100644\n--- /dev/null\n+++ b/scripts/f.py\n"
                "@@ -0,0 +1 @@\n+z = 3\n")


def a_repo(root: Path, name: str) -> str:
    repo = root / name
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)
    git("init", "-q")
    (repo / "app.py").write_text("x = 1\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
    return git("rev-parse", "HEAD").stdout.strip()


class AJudgeOfThreeRepos(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        bases = {name: a_repo(self.tmp, name) for name in ("first-repo", "agent-repo", "migrations-repo")}
        # T-1235's snapshot of the factory: its gates, prompt and profiles, for a made-up ticket of three repos.
        self.ticket = Ticket(id="T-1235", repo="first-repo", base=bases["first-repo"], text="# T\n",
                             suite="pipeline",
                             also=(RepoAt("agent-repo", bases["agent-repo"], suite="an-agent"),
                                   RepoAt("migrations-repo", bases["migrations-repo"])))
        self.base_asked = []
        base_suite = lambda t: self.base_asked.append(t.repo) or {"failed": [], "run": 1}
        self.judge = ClaudeJudge(self.tmp / "first-repo", self.tmp / "grade", self.tmp, base_suite,
                                 self.tmp / "tickets", new_id=lambda: "g1")

    def prepare(self):
        diff = join_diffs({"first-repo": OPS_CHANGE, "agent-repo": AGENT_CHANGE})
        case = JudgeCase(self.ticket, Change(1, diff), CheckResult(tests_run=0, new_failures=()), "STATUS: done\n")
        ready = self.judge.prepare(case)
        self.addCleanup(lambda: [subprocess.run(["git", "-C", str(self.tmp / r.repo), "worktree", "remove", "--force",
                                                 str(ready.folder / "work" / r.repo)], capture_output=True)
                                 for r in self.ticket.repos])
        return ready

    def test_each_repo_gets_its_own_checkout_with_its_part_applied(self):
        ready = self.prepare()
        work = ready.folder / "work"
        self.assertEqual((work / "first-repo" / "app.py").read_text(), "x = 1\ny = 2\n")
        self.assertEqual((work / "agent-repo" / "scripts" / "f.py").read_text(), "z = 3\n")
        self.assertEqual((work / "migrations-repo" / "app.py").read_text(), "x = 1\n")
        self.assertEqual((ready.folder / "review" / "agent-repo.diff").read_text(), AGENT_CHANGE)
        self.assertEqual((ready.folder / "review" / "migrations-repo.diff").read_text(), "")


    def test_only_the_touched_repos_with_a_suite_are_held_against_their_base(self):
        self.prepare()
        self.assertEqual(self.base_asked, ["first-repo", "agent-repo"])



if __name__ == "__main__":
    unittest.main()
