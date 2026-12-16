"""The git workspace, on a small real git repo made for the test."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.git_workspace import GitWorkspace, ReposWorkspace
from openfactory.domain.records import Change, RepoAt, Ticket
from openfactory.domain.repos import join_diffs, split_diff


class StrayFilesAreRemovedBeforeTesting(unittest.TestCase):
    """tidy(), on a small real git repo made for the test."""

    def test_a_probe_copy_and_a_database_go_and_planned_and_source_files_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, git = Path(tmp) / "repo", lambda *a: subprocess.run(["git", "-C", str(Path(tmp) / "repo"), *a], check=True, capture_output=True, text=True)
            repo.mkdir(); git("init", "-q"); (repo / "app.py").write_text("x = 1\n")
            git("add", "-A"); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
            ticket = Ticket("T-1", "repo", git("rev-parse", "HEAD").stdout.strip(), "text")
            work = GitWorkspace(repo, Path(tmp) / "work")
            try:
                work.join(ticket, {})
                (work.tree / "app.py").write_text("x = 1\nprint('DEBUG here')\n")
                (work.tree / "app.py.probe").write_text("copy\n")
                (work.tree / "main").write_bytes(b"SQLite format 3\x00" + bytes(range(256)))
                (work.tree / "planned.log").write_text("the plan lists this one\n")
                (work.tree / "new.py").write_text("y = 2\n")
                change, tidying = work.tidy(ticket, Change(1, ""), ["planned.log"])
            finally:
                work.close()
            self.assertEqual({(x["file"], x["why"]) for x in tidying.removed}, {("app.py.probe", "junk suffix"), ("main", "binary file (SQLite database)")})
            self.assertEqual(change.files, ("app.py", "new.py", "planned.log"))
            self.assertEqual([x["file"] for x in tidying.debug_lines], ["app.py"])


class TwoReposInOneWorkspace(unittest.TestCase):
    """ReposWorkspace (12-01): a ticket that writes two repos, each a small real git repo made for the test."""

    def make(self, root: Path, name: str, text: str) -> tuple[Path, str]:
        repo = root / name
        repo.mkdir()
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)
        git("init", "-q"); (repo / "app.py").write_text(text)
        git("add", "-A"); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
        base = git("rev-parse", "HEAD").stdout.strip()
        (repo / "app.py").write_text(text + "more = 1\n")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "the factory's change")
        return repo, base, git("rev-parse", "HEAD").stdout.strip()

    def test_parts_in_two_repos_join_into_one_prefixed_change_and_split_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ops, ops_base, ops_head = self.make(root, "ops", "a = 1\n")
            agent, agent_base, agent_head = self.make(root, "agent", "b = 1\n")
            ticket = Ticket("T-2", "ops", ops_base, "text", factory_head=ops_head,
                            also=(RepoAt("agent", agent_base, agent_head),))
            work = ReposWorkspace({"ops": ops, "agent": agent}, root / "work")
            try:
                factory = work.factory_diff(ticket)
                self.assertEqual(Change(1, factory).files, ("ops/app.py", "agent/app.py"))
                own = split_diff(factory, ["ops", "agent"])
                parts = {"a": join_diffs({"ops": own["ops"]}), "b": join_diffs({"agent": own["agent"]})}
                change, applied = work.join(ticket, parts)
                self.assertEqual(applied, {"a": "applied", "b": "applied"})
                self.assertEqual(change.diff, factory)
                self.assertEqual(work.read("agent/app.py"), "b = 1\nmore = 1\n")
                self.assertEqual(work.read_at_base(ticket, "agent/app.py"), "b = 1\n")
                (root / "work" / "agent" / "x.py.probe").write_text("junk\n")
                tidied, tidying = work.tidy(ticket, change, [])
                self.assertEqual([x["file"] for x in tidying.removed], ["agent/x.py.probe"])
                again = work.replace(ticket, factory, 2)
                self.assertEqual((again.revision, again.diff), (2, factory))
            finally:
                work.close()
