"""The History port over git: a file's past as of a commit, and never after it."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openfactory.adapters.outbound.git_history import GitHistory

DAY = 86400
BASE_DAY = 1_700_000_000


class AFilesPast(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = Path(cls.tmp.name)
        cls.git("init", "-q")
        commits = [(400, "ann", "old: before the year", {"a.py": "1\n"}),
                   (30, "ann", "add a and b", {"a.py": "1\n2\n", "b.py": "x\n"}),
                   (20, "bob", "Fix the bug in a", {"a.py": "1\n2\n3\n", "b.py": "x\ny\n"}),
                   (10, "ann", "a again, with c", {"a.py": "1\n2\n3\n4\n", "c.py": "c\n"}),
                   (5, "bob", "b alone", {"b.py": "z\n"})]
        for days_ago, who, subject, files in commits:
            cls.commit(BASE_DAY - days_ago * DAY, who, subject, files)
        cls.base = cls.git("rev-parse", "HEAD")
        cls.commit(BASE_DAY + DAY, "eve", "fix after the base: must not be seen", {"a.py": "later\n"})
        cls.ticket = SimpleNamespace(base=cls.base)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def git(cls, *args, env=None):
        return subprocess.run(["git", "-C", str(cls.repo), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()

    @classmethod
    def commit(cls, when, who, subject, files):
        for name, text in files.items():
            (cls.repo / name).write_text(text)
        stamp = f"{when} +0000"
        env = {"GIT_AUTHOR_NAME": who, "GIT_AUTHOR_EMAIL": f"{who}@example.invalid", "GIT_COMMITTER_NAME": who,
               "GIT_COMMITTER_EMAIL": f"{who}@example.invalid", "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp,
               "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": cls.tmp.name}
        cls.git("add", "-A", env=env)
        cls.git("commit", "-q", "-m", subject, env=env)

    def setUp(self):
        self.past = GitHistory(self.repo).history(self.ticket, ["a.py", "b.py", "new.py"])

    def test_commits_authors_and_fixes_are_counted_over_the_year_before_the_base(self):
        a = self.past["a.py"]
        self.assertEqual((a["commits"], len(a["authors"]), a["fixes"], a["lines_at_base"]), (3, 2, 1, 4))
        self.assertAlmostEqual(a["days_since_last"], 5.0, delta=6)      # its last change was 10 days before the last commit

    def test_nothing_after_the_base_is_seen(self):
        self.assertEqual(self.past["a.py"]["lines_at_base"], 4)
        self.assertNotIn("eve", " ".join(self.past["a.py"]["authors"]))
        self.assertEqual(self.past["a.py"]["commits"], 3)

    def test_authors_are_counted_not_named(self):
        for author in self.past["a.py"]["authors"]:
            self.assertRegex(author, r"^[0-9a-f]{8}$")

    def test_a_file_that_changed_with_another_in_at_least_half_its_commits_usually_goes_with_it(self):
        self.assertEqual(self.past["a.py"]["usually_with"], ["b.py"])       # 2 of a's 3 commits; c only 1
        self.assertEqual(self.past["b.py"]["usually_with"], ["a.py"])

    def test_a_file_that_was_not_there_has_no_past(self):
        self.assertEqual(self.past["new.py"], {"commits": 0, "authors": [], "fixes": 0, "days_since_last": None,
                                               "lines_at_base": 0, "usually_with": []})

    def test_no_files_asked_about_is_no_work(self):
        self.assertEqual(GitHistory(self.repo).history(self.ticket, []), {})


if __name__ == "__main__":
    unittest.main()
