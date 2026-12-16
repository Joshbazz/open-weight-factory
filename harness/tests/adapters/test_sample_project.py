"""The sample repo (../../samples/bookshelf) and its ticket DEMO-001, checked the way a round checks them: through
the kit's run-tests. Each suite's python is a venv's in a real round; here it is this python under the venv's
name, so nothing is installed (this python needs pytest)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound import factory_code
from openfactory.adapters.outbound.plain_suites import PlainSuites, checker_class
from tests.support import HARNESS, ROOT, TICKETS

SAMPLE = HARNESS / "samples" / "bookshelf"
HOLDOUT = ROOT / "tickets" / "DEMO-001" / "holdout" / "test_holdout_reservations.py"


def python_for(checker, ticket) -> None:
    """This python where the suite's venv would be."""
    python = checker.deps(ticket) / ticket.repo / ticket.suite / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)


class TheSampleAndItsTicket(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.ticket = TICKETS.ticket("DEMO-001")
        self.work = self.tmp / "work"
        shutil.copytree(SAMPLE, self.work / "bookshelf", ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        self.checker = PlainSuites(None, self.tmp / "out", self.tmp / "runs", None)
        python_for(self.checker, self.ticket)

    def suite(self, name="base", extra=()):
        args = [self.ticket.repo, self.ticket.suite, "--junit", f"/out/junit/{name}.xml", *extra]
        ran = self.checker.in_docker(self.ticket, self.work, args, self.tmp / "out", name)
        return ran, self.checker._read(self.ticket, self.tmp / "out" / "junit" / f"{name}.xml")

    def test_the_ticket_is_a_kit_ticket_in_the_sample_repo(self):
        self.assertEqual((self.ticket.repo, self.ticket.app, self.ticket.suite), ("bookshelf", "apps/library", "library"))
        self.assertEqual(factory_code.snapshot(self.ticket), HARNESS / "kit")
        self.assertIs(checker_class(self.ticket), PlainSuites)
        self.assertEqual(TICKETS.holdouts("DEMO-001"), 12)

    def test_the_holdout_file_has_as_many_checks_as_the_manifest_says_and_a_test_for_each(self):
        text = (ROOT / "tickets" / "DEMO-001" / "holdouts.verifier-only.md").read_text().split("\n", 1)[1].strip()
        _lead, checks = factory_code.module(self.ticket, "services").split_checks(text)
        self.assertEqual(len(checks), 12)
        for number in range(1, 13):
            self.assertIn(f"def test_h{number}_", HOLDOUT.read_text())

    def test_the_ticket_says_nothing_of_its_holdouts(self):
        self.assertNotIn("holdout", self.ticket.text.lower())

    def test_the_base_suite_is_green_through_the_kits_run_tests(self):
        ran, (failed, total) = self.suite()
        self.assertEqual((ran["rc"], failed, total), (0, set(), 38), ran["stdout"][-2000:])

    def test_the_holdout_tests_are_red_on_the_base(self):
        shutil.copy(HOLDOUT, self.work / "bookshelf" / "apps" / "library" / "tests")
        ran, _ = self.suite("holdout", ["--", "tests/test_holdout_reservations.py", "-q", "-p", "no:cacheprovider"])
        self.assertNotEqual(ran["rc"], 0)

    def test_make_repo_gives_the_base_commit_every_time(self):
        made = subprocess.run([str(HARNESS / "samples" / "make-repo.sh"), str(self.tmp / "repo")],
                              capture_output=True, text=True, check=True)
        self.assertEqual(made.stdout.strip(), self.ticket.base)
        again = subprocess.run([str(HARNESS / "samples" / "make-repo.sh"), str(self.tmp / "repo")],
                               capture_output=True, text=True, check=True)
        self.assertEqual(again.stdout.strip(), self.ticket.base)
        tracked = subprocess.run(["git", "-C", str(self.tmp / "repo"), "ls-files"], capture_output=True, text=True)
        self.assertNotIn("__pycache__", tracked.stdout)

    def test_the_verifiers_run_tests_uses_the_venv_the_round_made(self):
        """openfactory/bin/run-tests is what the verifier's session calls. Its venvs are the round's, under
        LAB_RUNS, not somewhere in the review folder."""
        review = self.tmp / "review"
        shutil.copytree(self.work, review / "work")
        (review / "out").mkdir()
        env = dict(os.environ, LAB_TICKET="DEMO-001", LAB_GRADE=str(review), LAB_RUNS=str(self.tmp / "runs"))
        ran = subprocess.run([sys.executable, str(HARNESS / "openfactory" / "bin" / "run-tests"), "bookshelf", "library"],
                             env=env, capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
        self.assertIn("38 passed", ran.stdout)
        self.assertTrue((review / "out" / "run-tests-1.log").exists())


if __name__ == "__main__":
    unittest.main()
